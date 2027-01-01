"""Frozen launch policy on Harbor 0.32.0's Pi session/ATIF adapter."""
import json
import shlex

from harbor.agents.installed.pi import Pi, _PI_LOG_FILTER
from harbor.verifier.verifier import Verifier

from attempt import c
from gateway.server import COMPACTION, TOOLS, validate_context

FLAGS = ("--offline --no-extensions --no-mcp --no-skills --no-prompt-templates --no-context-files "
         "-e /opt/pcb-tools/pi_extensions/submit_pcb.ts --tools " + ",".join(TOOLS))
CONFIG = "/tmp/harbor-pi-agent"


def models(config):
    validate_context(config["context"])
    # The built-in Codex client extracts a real account claim from the bearer.
    # Use the wire-compatible Responses client with a disposable bearer instead.
    mode = config["mode"]
    api = "openai-responses" if mode == "openai-codex" else mode
    base = "http://127.0.0.1:18432"
    if api.startswith("openai-"):
        base += "/v1"
    elif api == "google-generative-ai":
        base += "/v1beta"
    provider = dict(baseUrl=base, api=api, apiKey="$PCB_GATEWAY_TOKEN", authHeader=True,
                    models=[dict(id=config["model"], reasoning=True, contextWindow=config["context"],
                                 maxTokens=config["max_output"])])
    return {"providers": {"harbor-endpoint": provider}}


class PcbPi(Pi):
    def get_version_command(self):
        return "pi --version"

    async def install(self, environment):
        result = await self.exec_as_agent(environment, "pi --version")
        c.require(result.stdout.strip() == "1.3.0", "unexpected Pi version")
        self._version = "1.3.0"

    async def run(self, instruction, environment, context):
        slot = environment.slot
        cfg = slot.config
        c.require(self.model_name == "harbor-endpoint/" + cfg["model"]
                  and self.options.reasoning_effort == cfg["effort"], "agent config drift")
        c.require(cfg["compaction"] == COMPACTION and cfg["retry"] is False, "Pi settings drift")
        settings = {"retry": {"enabled": False}, "compaction": cfg["compaction"]}
        (self.logs_dir / "prompt.md").write_text(instruction, encoding="utf8")
        session = self.environment_logs_dir / self._SESSIONS_DIRECTORY
        log = self.environment_logs_dir / self._OUTPUT_FILENAME
        setup = f"""set -eu
test ! -e {CONFIG}
mkdir -m 700 {CONFIG}
mkdir -p {session}
printf %s {shlex.quote(json.dumps(models(cfg)))} > {CONFIG}/models.json
printf %s {shlex.quote(json.dumps(settings))} > {CONFIG}/settings.json
test "$(ls /sys/class/net)" = lo
test ! -w /exam
test -z "$(ls -A /exam)"
test "$(cat /sys/fs/cgroup/memory.max)" = 8589934592
test "$(cat /sys/fs/cgroup/memory.swap.max)" = 0
"""
        await self.exec_as_agent(environment, setup)
        slot.begin()
        command = f"""set -o pipefail
export PI_CODING_AGENT_DIR={CONFIG}
printf %s "$PCB_INSTRUCTION" | pi --print --mode json --session-dir {session} \
--provider harbor-endpoint --model {shlex.quote(cfg['model'])} --thinking {cfg['effort']} {FLAGS} \
2>&1 | node -e {shlex.quote(_PI_LOG_FILTER)} > {log}
"""
        try:
            result = await environment.exec(command, env=dict(
                PCB_INSTRUCTION=instruction, PCB_GATEWAY_TOKEN=slot.gateway.token,
                PCB_INTAKE_TOKEN=slot.intake.token, PCB_INTAKE_SOCKET="/run/pcb-intake/intake.sock"))
            slot.exit_code = result.return_code
        finally:
            slot.end()


class PcbVerifier(Verifier):
    """Keep WP2's full JSON receipt. Harbor's VerifierResult admits only numbers."""
    def _parse_reward_json(self):
        data = c.read(self.trial_paths.reward_json_path)
        c.require(data["status"] != "INVALID_OR_EVALUATION_ERROR", "unresolved evaluation")
        return {k: v for k, v in data.items() if c.numeric(v)}
