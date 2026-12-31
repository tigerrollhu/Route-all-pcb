"""One organizer process per timed slot. Only the socket is visible to the contestant."""
import argparse
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import re
import secrets
import socket
import socketserver
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from attempt import binding, c, load_receipt, load_start, publish, start_attempt, sync_dir

MAX_BYTES = 256 * 1024**2


class Intake:
    def __init__(self, plan_dir, method, case, seed, *, token=None, now=time.perf_counter_ns,
                 on_submitted=None):
        plan = c.opened("tournament", c.read(plan_dir / "plan.json"))
        fields = binding(plan, method, case, seed)
        self.slot = plan_dir / "attempts" / method / case / str(seed)
        self.now = now
        self.token = token or secrets.token_urlsafe(32)
        self.on_submitted = on_submitted
        self.lock = threading.Lock()
        self.start = (load_start(self.slot, fields) if self.slot.exists()
                      else start_attempt(self.slot, fields, now))
        self.receipt = load_receipt(self.slot, self.start)
        self.closed = bool(self.receipt or (self.slot / "outcome.json").exists())
        self.deadline = self.start["start_ns"] + c.BUDGET_S * 10**9

    def status(self):
        receipt = self.receipt
        end = receipt["end_ns"] if receipt else self.now()
        return dict(remaining_s=max(0, self.deadline - end) / 1e9,
                    elapsed_s=(end - self.start["start_ns"]) / 1e9,
                    budget_s=c.BUDGET_S, submitted=bool(receipt),
                    closed=self.closed or end > self.deadline)

    def submit(self, stream, length):
        if not self.lock.acquire(blocking=False):
            return 409, {"error": "another submission is in progress"}
        try:
            if self.receipt:
                return 409, {"error": "already submitted"}
            if self.closed or self.now() > self.deadline:
                return 410, {"error": "attempt closed"}
            if length < 1 or length > MAX_BYTES:
                return 413, {"error": "expected 1 to 268435456 bytes"}
            return self._receive(stream, length)
        finally:
            self.lock.release()

    def _receive(self, stream, length):
        sha = hashlib.sha256()
        pcb = self.slot / "intake.kicad_pcb"
        out = tempfile.NamedTemporaryFile(dir=self.slot, delete=False)
        tmp = Path(out.name)
        try:
            with out:
                while length:
                    chunk = stream.read(min(length, 1024**2))
                    if not chunk:
                        return 400, {"error": "truncated body"}
                    if out.tell() == 0 and not re.match(rb"^(?:\xef\xbb\xbf)?\s*\(kicad_pcb(?:\s|\))", chunk):
                        return 400, {"error": "expected a KiCad PCB header"}
                    sha.update(chunk)
                    out.write(chunk)
                    length -= len(chunk)
                out.flush()
                os.fsync(out.fileno())
            os.link(tmp, pcb)
            self.closed = True  # any storage/signing failure from here requires review
            sync_dir(self.slot)
            end = self.now()
            if end > self.deadline:
                pcb.unlink()
                sync_dir(self.slot)
                return 410, {"error": "deadline passed during intake"}
            delta = end - self.start["start_ns"]
            c.require(delta > 0, "invalid organizer clock")
            receipt = dict(**self.start, end_ns=end, elapsed_s=delta / 1e9, submitted_sha=sha.hexdigest())
            publish(self.slot / "clock.json", c.seal("timed_authorization", receipt))
            self.receipt = receipt
            return 200, {k: receipt[k] for k in ("attempt_id", "submitted_sha", "elapsed_s")}
        finally:
            tmp.unlink(missing_ok=True)


class Handler(BaseHTTPRequestHandler):
    timeout = 30

    def log_message(self, *args):
        pass  # never log request headers or untrusted paths

    def reply(self, status, body):
        data = c.jdump(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def authorized(self):
        tokens = self.headers.get_all("X-Intake-Token", [])
        if len(tokens) == 1 and hmac.compare_digest(tokens[0].encode(), self.server.intake.token.encode()):
            return True
        self.reply(403, {"error": "invalid attempt token"})
        return False

    def do_GET(self):
        if self.authorized():
            if self.path == "/time":
                self.reply(200, self.server.intake.status())
            else:
                self.reply(404, {"error": "unknown endpoint"})

    def do_POST(self):
        if not self.authorized():
            return
        if self.path != "/submit":
            return self.reply(404, {"error": "unknown endpoint"})
        lengths = self.headers.get_all("Content-Length", [])
        if "Transfer-Encoding" in self.headers or len(lengths) != 1 or not re.fullmatch("[0-9]{1,12}", lengths[0]):
            return self.reply(400, {"error": "one explicit Content-Length required"})
        intake = self.server.intake
        try:
            code, body = intake.submit(self.rfile, int(lengths[0]))
        except TimeoutError:
            return self.reply(408, {"error": "incomplete upload"})
        except (OSError, ValueError):
            self.reply(500, {"error": "organizer intake failure"})
            raise
        try:
            self.reply(code, body)
        finally:
            if code == 200 and intake.on_submitted:
                intake.on_submitted(intake.receipt)


def listen(intake, address):
    if isinstance(address, tuple):
        server = ThreadingHTTPServer(address, Handler)
    else:
        class UnixServer(socketserver.ThreadingUnixStreamServer):
            daemon_threads = True

        # A killed process leaves a socket inode behind. Never unlink a live listener.
        address = Path(address)
        if not address.is_symlink() and address.is_socket():
            with socket.socket(socket.AF_UNIX) as probe:
                try:
                    probe.connect(str(address))
                except ConnectionRefusedError:
                    address.unlink()
                else:
                    raise RuntimeError("intake socket already in use")
        server = UnixServer(str(address), Handler)
        os.chmod(address, 0o666)  # bind only this socket into the container
    server.intake = intake
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--private", type=Path, required=True, help="directory containing organizer.key")
    parser.add_argument("--case", required=True)
    parser.add_argument("--method", required=True)
    parser.add_argument("--seed", type=int, required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--socket", type=Path, help="new socket in a private directory")
    group.add_argument("--tcp", metavar="HOST:PORT")
    args = parser.parse_args()
    c.DB = args.private
    token = os.environ.get("PCB_INTAKE_TOKEN")
    if not token or len(token) < 32:
        parser.error("supply a fresh random PCB_INTAKE_TOKEN of at least 32 characters")
    address = args.socket
    if args.tcp:
        host, port = args.tcp.rsplit(":", 1)
        address = (host, int(port))
    intake = Intake(args.plan, args.method, args.case, args.seed, token=token)
    with listen(intake, address) as server:
        try:
            print(c.jdump(intake.status()), flush=True)
            server.serve_forever()
        finally:
            if args.socket:
                args.socket.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
