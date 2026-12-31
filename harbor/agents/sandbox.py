"""Harbor environment for two fixed local images, with no Compose sidecar or network."""
import asyncio
from contextvars import ContextVar
import os
from pathlib import Path
import subprocess
import uuid

from harbor.environments.base import BaseEnvironment, EnvironmentCapabilities, ExecResult

from attempt import c
from build_tasks import AGENT, VERIFIER
from gateway.server import redact

CURRENT = ContextVar("organizer_slot")
BASE = "/opt/route-all-pcb/for_score/benchmark_v1.7.6"
MEMORY = 8589934592


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True).strip()


class Sandbox(BaseEnvironment):
    capabilities = EnvironmentCapabilities(disable_internet=True, mounted=True)

    @staticmethod
    def type():
        return "pcb-docker"

    def _validate_definition(self):
        self.slot = CURRENT.get()
        self.image = self.task_env_config.docker_image
        self.name = "pcb-" + uuid.uuid4().hex
        c.require(self.image in (AGENT, VERIFIER) and self._network_disabled,
                  "only pinned offline containers are supported")

    async def start(self, force_build):
        s = self.slot
        args = ["run", "-d", "--network=none", "--name", self.name, "--pull=never"]
        if self.image == AGENT:
            c.require(self.task_env_config.memory_mb == 8192, "wrong memory policy")
            args += [f"--memory={MEMORY}", f"--memory-swap={MEMORY}",
                     "-v", f"{s.public}:/exam:ro",
                     "-v", f"{s.ipc}/intake.sock:/run/pcb-intake/intake.sock:ro",
                     "-v", f"{s.ipc}/gateway.sock:/run/pcb-gateway/gateway.sock:ro"]
            cmd = ["python", "/opt/pcb-tools/gateway_bridge.py"]
            s.container = self.name
        else:
            c.require(s.intake is not None and s.finished, "missing organizer decision")
            args += [*trusted_mounts(s.root), "-v", f"{s.root}/plan/plan.json:{BASE}/plan/plan.json:ro",
                     "-v", f"{s.intake.slot}:{BASE}/plan/{s.intake.slot.relative_to(s.root / 'plan')}",
                     "-v", f"{self.trial_paths.verifier_dir}:/logs/verifier",
                     "-e", "PCB_METHOD=pi", "-e", f"PCB_CASE={s.case}", "-e", f"PCB_SEED={s.seed}"]
            for filename in ("start.json", "clock.json", "intake.kicad_pcb"):
                path = s.intake.slot / filename
                if path.is_file():
                    args += ["-v", f"{path}:{BASE}/plan/{path.relative_to(s.root / 'plan')}:ro"]
            if not s.intake.receipt:
                args += ["-e", "PCB_FAILURE=" + s.failure, "-e", f"PCB_ELAPSED_S={s.elapsed}"]
            cmd = ["sleep", "infinity"]
        digest = s.config["images"][self.image]["image_id"]
        docker(*args, digest, *cmd)
        observed = docker("inspect", "-f", "{{.Image}} {{.HostConfig.NetworkMode}} "
                          "{{.HostConfig.Memory}} {{.HostConfig.MemorySwap}}", self.name).split()
        c.require(observed[:2] == [digest, "none"], "wrong image/network")
        if self.image == AGENT:
            c.require(observed[2:] == [str(MEMORY)] * 2, "wrong Docker limits")
            docker("exec", "-u", "root", self.name, "install", "-d", "-o", "agent", "-g", "agent",
                   "/logs/agent", "/logs/artifacts")
        s.observed[self.image] = observed

    async def stop(self, delete):
        subprocess.run(["docker", "rm", "-f", self.name], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=True)

    async def exec(self, command, cwd=None, env=None, timeout_sec=None, user=None):
        env = self._merge_env(env) or {}
        args = ["docker", "exec"]
        if cwd:
            args += ["-w", str(cwd)]
        if (owner := self._resolve_user(user)) is not None:
            args += ["-u", str(owner)]
        for key in env:
            args += ["-e", key]  # never put bearer values on a command line
        proc = await asyncio.create_subprocess_exec(
            *args, self.name, "bash", "-c", command, env={**os.environ, **env},
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout_sec)
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        return ExecResult(return_code=proc.returncode, stdout=self.clean(stdout), stderr=self.clean(stderr))

    def clean(self, data):
        s = self.slot
        return redact(data.decode("utf8", "replace"), [s.gateway.token, s.intake_token])

    def is_path_mounted(self, environment_path, host_path):
        return (self.image == VERIFIER and str(environment_path) == "/logs/verifier"
                and Path(host_path) == self.trial_paths.verifier_dir)

    async def download_dir(self, source_dir, target_dir):
        # Never bind a writable host directory to the contestant or unpack its tar.
        c.require(self.image == AGENT and str(source_dir) == "/logs/agent", "unexpected log source")
        target = Path(target_dir)
        for remote, local in (("pi.txt", "pi.txt"), ("pi/sessions/*.jsonl", "pi/sessions/session.jsonl")):
            result = await self.exec(f'cat /logs/agent/{remote}', user="agent", timeout_sec=30)
            if result.return_code == 0:
                path = target / local
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_text(result.stdout, encoding="utf8")

    async def upload_dir(self, source_dir, target_dir):
        # Single-step only. No host-generated logs or artifacts flow back into either sandbox.
        c.require(str(target_dir) in ("/logs/agent", "/logs/artifacts"), "unexpected upload")

    async def upload_file(self, source_path, target_path):
        raise RuntimeError("file transfer disabled")

    async def download_file(self, source_path, target_path):
        raise RuntimeError("file transfer disabled")


def trusted_mounts(root):
    return ["--user", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/tmp",
            "-v", f"{root}/catalog:{BASE}/catalog:ro",
            "-v", f"{root}/private/organizer.key:{BASE}/private/organizer.key:ro"]
