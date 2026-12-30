"""Per-attempt, fail-closed Windows tools for the Core30 model loop.

Run under the v1.7.6 controller's Job. Only the two KiCad runtimes and the
reviewed adapter sources are used from older work, never an old answer or DSN.
"""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import stat
import time

BASE = Path(__file__).resolve().parent
SUPPORT = BASE / "support"
ADAPTER = SUPPORT / "adapter"
_local = BASE / "runtimes.local.json"
_paths = json.loads(_local.read_text(encoding="utf-8-sig")) if _local.exists() else {}
PY_RUNTIME = (BASE / _paths.get("python", "runtime/python")).resolve()
NATIVE_RUNTIME = (BASE / _paths.get("native", "runtime/native")).resolve()
DRC_CALL_S = 1200
INPUTS = {"input.kicad_pcb", "input.kicad_pro", "input.kicad_dru", "challenge.json"}
ADAPTER_SHA = {
    "entry.py": "49d02a55f08e0c628b45fed43d507891798a49a1553215776f23b73363eadca7",
    "boardio.py": "f43f238db035bf9a8e2b2340f4aad3fe1c7dfc4b715c696b165bc732d06efb42",
    "fr_pipeline.py": "4ee59f3b99975d875943575ae4799f9ebb626eaa0b49e679992367d77f019513",
    "specctra_export.py": "099fad3d62150b57093f56b99dd31253d154fb2a6fd81267cec7d8a987110130",
    "public_geometry.py": "61c5b06b906f0f68d7e524e489820e2aafa700a123e0c493904356f011f6fd94",
    "child.py": "46658816684cec163cc1e192b522eb5993f17503719360bac9a6764301085e1a",
}


class IsolationError(RuntimeError):
    """Stop the attempt rather than exposing untrusted data to the caller."""


_HELPERS = {
    SUPPORT / "lab/execute.py": PY_RUNTIME / "lab/execute.py",
    SUPPORT / "lab/probe.py": PY_RUNTIME / "lab/probe.py",
    SUPPORT / "harness/kquiet.py": NATIVE_RUNTIME / "pcbr/harness/kquiet.py",
    SUPPORT / "harness/kboard.py": NATIVE_RUNTIME / "pcbr/harness/kboard.py",
}


def dependencies() -> list[Path]:
    """Sources locked at registration, including the isolated runtime helpers."""
    return [*(ADAPTER / name for name in ADAPTER_SHA), *_HELPERS]


def check_runtime():
    for root in (PY_RUNTIME, NATIVE_RUNTIME):
        if not (root / "bin/python.exe").is_file():
            raise IsolationError("Missing KiCad runtime. See core30/README.md and runtimes.local.json")
    if PY_RUNTIME == NATIVE_RUNTIME:
        raise IsolationError("Use separate Python and native runtime directories")
    for source, target in _HELPERS.items():
        if not target.is_file() or _sha(target) != _sha(source):
            raise IsolationError(f"Missing or changed runtime helper: {target}")
    found = demo_boards()
    if found:
        raise IsolationError("KiCad's finished demo boards are readable from the sandbox, and one of them answers task H01. "
                             "Delete these folders: " + "; ".join(sorted({str(p) for p in found})))


def demo_boards():
    """Demo folders with boards where model code can read: its own runtime, and Program Files, which Windows opens to every AppContainer."""
    places = [PY_RUNTIME / "share/kicad/demos"]
    for name in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        if os.environ.get(name):
            places += (Path(os.environ[name]) / "KiCad").glob("*/share/kicad/demos")
    return [p for p in places if p.is_dir() and next(p.rglob("*.kicad_pcb"), None)]


def _sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _regular(path):
    info = path.lstat()
    if ((getattr(info, "st_file_attributes", 0) or 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
        raise IsolationError("Unsafe file in tool workspace")
    return info.st_size


def _copy(src, dst, expected=None):
    _regular(src)
    with src.open("rb") as inp, dst.open("xb") as out:
        shutil.copyfileobj(inp, out)
    if _sha(dst) != (expected or _sha(src)):
        raise IsolationError("Tool artifact digest mismatch")


def _inputs(folder):
    if {x.name for x in folder.iterdir()} != INPUTS:
        raise IsolationError("Exactly four public exam files are required")
    for name in INPUTS:
        _regular(folder / name)
    return {name: _sha(folder / name) for name in sorted(INPUTS)}


def valid_pcb_name(name):
    return (isinstance(name, str)
            and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,78}\.kicad_pcb", name) is not None
            and not Path(name).is_reserved())


def _pcb(work, name):
    if not valid_pcb_name(name):
        raise ValueError("Use a simple local .kicad_pcb filename")
    path = work / name
    if not os.path.lexists(path) or not _regular(path):
        raise ValueError("PCB file missing or empty")
    return path


def _save(path, data):
    with path.open("x", encoding="utf8") as out:
        json.dump(data, out, ensure_ascii=False, allow_nan=False)


def _read(path):
    _regular(path)
    return json.loads(path.read_bytes())


def _clip(text, size=11000):
    if len(text) <= size:
        return text
    return text[:size*3//5] + "\n[output clipped]\n" + text[-(size*2//5):]


class ToolSession:
    def __init__(self, exam: Path, root: Path, deadline: float, seed: int):
        self.exam = Path(exam).resolve(strict=True)
        self.root = Path(root).resolve()
        self.work = self.root / "work"
        self.deadline = deadline
        self.seed = seed
        self.used_fr = self.submitted = False
        self.step = 0
        self._snapshots = {}
        self._box = None

    def _remaining(self):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Tool session deadline reached")
        return remaining

    def _job_budget(self, cap):
        # The outer Job enforces the exact limit. Leave time to release the
        # inner AppContainer, short drive aliases and open file handles.
        duration = self._remaining() - 2.0
        if duration <= 0:
            raise TimeoutError("Insufficient time to start a tool")
        return min(cap, duration)

    def __enter__(self):
        self._remaining()
        if os.name != "nt" or not __debug__:
            raise IsolationError("Core30 requires Windows AppContainer and normal Python without -O")
        check_runtime()
        if __package__:
            from .tool_runtime import container_win
        else:
            from tool_runtime import container_win
        self.win = container_win
        self.expected = _inputs(self.exam)
        self.root.mkdir(parents=True, exist_ok=False)
        self._box = self.win.Container(self.work, PY_RUNTIME)
        try:
            self._inode = self.work.lstat().st_ino
            self._copy_exam(self.root, self._box)
            for name in ("cfg", "local", "roaming"):
                (self.work / name).mkdir()
            (self.root / "snapshots").mkdir()
            self._blocked = {
                "original": str(self.exam / "input.kicad_pcb"),
                "controller": str(BASE / "tools_env.py"),
                "identity": str(self.root / "identity.json"),
            }
            self._probe()
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def _copy_exam(self, folder, box):
        exam = folder / "exam"
        exam.mkdir()
        for name, checksum in self.expected.items():
            _copy(self.exam / name, exam / name, checksum)
        self.win.allow_read(exam, box.sidtext)

    def __exit__(self, *_):
        if self._box:
            self._box.close()
            self._box = None
            if _inputs(self.exam) != self.expected or _inputs(self.root / "exam") != self.expected:
                raise IsolationError("Input changed")

    def _probe(self):
        denied = dict(self._blocked, router=str(NATIVE_RUNTIME / "freerouting-2.6.0.jar"),
                      native=str(NATIVE_RUNTIME / "bin/python.exe"))
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            sock.listen(1)
            _save(self.work / "probe.json", {"blocked": denied, "port": sock.getsockname()[1]})
            info = self._python_job("probe.py", [], 35, self.root)
        if info["rc"] or (self.work / "probe.json").exists():
            raise IsolationError(f"Sandbox probe failed, status {info['rc']}")
        evidence = _read(self.work / "fence.json")
        _save(self.root / "fence.json", evidence)
        if evidence["child_rc"]:
            raise IsolationError("Child probe failed")
        for name in ("parent", "child"):
            e = evidence[name]
            if (e["denied"] != dict.fromkeys(denied, 5) or e["loopback_connect"] != 10013
                    or e["unknown_env"] or e["own"] or e["binary"] or e["exam"]
                    or e["write_binary"] != 5 or e["write_exam"] != 5):
                raise IsolationError(f"Sandbox denial checks failed for {name}")

    def _python_job(self, script, args, seconds, folder):
        cmd = [PY_RUNTIME / "bin/python.exe", "-I", "-B", "-X", "utf8", "-u",
               PY_RUNTIME / "lab" / script, *args]
        info = self._box.run(cmd, self._job_budget(seconds), 3,
                             {"B2_RUNTIME": str(PY_RUNTIME)})
        _save(folder / "job.json", info)
        self._remaining()
        return info

    def _check(self):
        self._remaining()
        if not self._box or self.submitted:
            raise RuntimeError("Inactive tool session")
        s = self.work.lstat()
        if s.st_ino != self._inode or s.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise IsolationError("Workspace root changed")

    def _snapshot(self):
        self._check()
        changes = []
        total = seen = 0
        def failed(exc):
            raise IsolationError("Unable to inspect workspace") from exc
        for parent, dirs, files in os.walk(self.work, onerror=failed):
            for name in sorted(dirs + files):
                path = Path(parent) / name
                seen += 1
                info = path.lstat()
                if seen > 20000 or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    raise IsolationError("Invalid workspace tree")
                if stat.S_ISDIR(info.st_mode):
                    continue
                total += _regular(path)
                if total > 2 * 1024**3:
                    raise IsolationError("Oversized workspace")
                suffix = path.suffix.lower()
                if suffix not in {".py", ".kicad_pcb", ".kicad_pro", ".kicad_dru"}:
                    continue
                key = path.relative_to(self.work).as_posix()
                sha = _sha(path)
                if self._snapshots.get(key) == sha:
                    continue
                target = self.root / "snapshots" / (sha + suffix)
                if not target.exists():
                    _copy(path, target, sha)
                self._snapshots[key] = sha
                changes.append({"path": key, "sha256": sha})
        return changes

    def _python(self, folder, code, seconds):
        if len(code) > 100000:
            raise ValueError("Split the Python action into smaller pieces")
        request = folder / "request"
        request.mkdir()
        src = request / "action.py"
        src.write_text(code, encoding="utf8")
        self.win.allow_read(request, self._box.sidtext)
        log = self.work / ("stdout_" + secrets.token_hex(8) + ".txt")
        info = self._python_job("execute.py", [src, log.name], min(600, max(2, seconds or 150)), folder)
        self._check()
        text = ""
        if os.path.lexists(log):
            size = _regular(log)
            with log.open("rb") as stream:
                data = stream.read(262144)
                if size > 262144:
                    stream.seek(-32768, 2)
                    data += b"\n[clipped]\n" + stream.read()
            text = data.decode("utf8", "replace")
        return {"ok": info["rc"] == 0, "rc": info["rc"], "status": info["status"], "output": _clip(text)}

    def _native(self, folder, action, src):
        code = folder / "adapter"
        code.mkdir()
        for name, checksum in ADAPTER_SHA.items():
            _copy(ADAPTER / name, code / name, checksum)
        _copy(BASE / "tool_runtime/native.py", code / "native.py")
        work = folder / "work"
        with closing(self.win.Container(work, NATIVE_RUNTIME, lpac=False)) as box:
            self.win.allow_read(code, box.sidtext)
            self._copy_exam(folder, box)
            _save(work / "probe.json", self._blocked)
            if src:
                _copy(src, work / "source.kicad_pcb")
                for ext in (".kicad_pro", ".kicad_dru"):
                    _copy(self.exam / ("input" + ext), work / ("source" + ext), self.expected["input" + ext])
            cmd = [NATIVE_RUNTIME / "bin/python.exe", "-I", "-B", "-X", "utf8", "-u",
                   code / "native.py", action, str(self.seed)]
            with self.win.short_path(NATIVE_RUNTIME) as home, self.win.short_path(work) as temp:
                info = box.run(cmd, self._job_budget(DRC_CALL_S if src else self._remaining()), 3,
                               {"B2_RUNTIME": home, "B2_TEMP": temp})
            _save(folder / "job.json", info)
        self._remaining()
        if _inputs(folder / "exam") != self.expected or not (work / "sandbox.json").is_file():
            raise IsolationError("Native tool isolation check failed")
        if info["rc"]:
            return {"ok": False, "error": f"{action} failed", "status": info["status"], "rc": info["rc"]}
        result = _read(work / "result.json")
        if action == "freerouting":
            name = "fr_raw.kicad_pcb"
            _copy(work / "raw.kicad_pcb", self.work / name, result["pcb_sha256"])
            return {"ok": True, "file": name, "pcb_sha256": result["pcb_sha256"]}
        if result["pcb_sha256"] != _sha(src):
            raise IsolationError("DRC input digest mismatch")
        name = f"drc_{self.step:04d}.json"
        _copy(work / f"native_{result['query']}.drc.json", self.work / name, result["report_sha"])
        return {"ok": True, "report": name, **{key: result[key] for key in (
            "pcb_sha256", "tracks", "vias", "unmet", "native_open", "error_types", "WL_mm")},
            "open_nets": result["open_nets"][:50]}

    def execute(self, action: dict):
        self._check()
        self.step += 1
        folder = self.root / f"a{self.step:04d}"
        folder.mkdir()
        kind = action.get("action")
        arg = action.get("argument")
        try:
            if not isinstance(arg, str):
                raise ValueError("Expected a string argument")
            if kind == "python":
                result = self._python(folder, arg, action.get("timeout_s", 0))
            elif kind == "drc":
                if os.path.lexists(self.work / f"drc_{self.step:04d}.json"):
                    raise ValueError("Reserved DRC filename occupied")
                result = self._native(folder, kind, _pcb(self.work, arg))
            elif kind == "freerouting":
                if arg != "raw" or self.used_fr or os.path.lexists(self.work / "fr_raw.kicad_pcb"):
                    raise ValueError("Use raw once on the blank board. Reserve fr_raw.kicad_pcb")
                self.used_fr = True
                result = self._native(folder, kind, None)
            else:
                raise ValueError("Unknown action")
        except ValueError as exc:
            result = {"ok": False, "error": str(exc)}
        changes = self._snapshot()
        _save(folder / "changes.json", changes)
        result["changed_pcbs"] = [x["path"] for x in changes if x["path"].lower().endswith(".kicad_pcb")][:50]
        self._remaining()
        return result

    def submission(self, filename: str) -> Path:
        self._check()
        src = _pcb(self.work, filename)
        if _inputs(self.root / "exam") != self.expected:
            raise IsolationError("Modified input at submission")
        _save(self.root / "submission.json", {"file": filename, "sha256": _sha(src), "step": self.step + 1})
        self._remaining()
        self.submitted = True
        return src
