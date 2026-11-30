"""Expose the sealed app on loopback through Docker exec, preserving streaming HTTP."""

import argparse
import socket
import subprocess
from io import BufferedReader
from socketserver import StreamRequestHandler, ThreadingTCPServer
from threading import Thread
from typing import cast

IN_CONTAINER = """import os
import selectors
import socket
import sys

with socket.create_connection(("127.0.0.1", 8460), timeout=10) as app:
    app.settimeout(None)
    with selectors.DefaultSelector() as poll:
        poll.register(app, selectors.EVENT_READ)
        poll.register(sys.stdin.buffer, selectors.EVENT_READ)
        while True:
            for key, _ in poll.select():
                if key.fileobj is app:
                    data = app.recv(65536)
                    if not data:
                        sys.exit(0)
                    sys.stdout.buffer.write(data)
                    sys.stdout.buffer.flush()
                else:
                    data = os.read(sys.stdin.fileno(), 65536)
                    if data:
                        app.sendall(data)
                    else:
                        poll.unregister(sys.stdin.buffer)
                        app.shutdown(socket.SHUT_WR)
"""


class LocalServer(ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, port: int, project: str) -> None:
        self.command = [
            "docker",
            "compose",
            "-f",
            "docker-compose.yml",
            "-f",
            "compose.offline.yml",
            "-p",
            project,
            "exec",
            "-T",
            "app",
            "python",
            "-u",
            "-c",
            IN_CONTAINER,
        ]
        super().__init__(("127.0.0.1", port), Relay)


class Relay(StreamRequestHandler):
    def handle(self) -> None:
        if not isinstance(self.server, LocalServer):
            return
        process = subprocess.Popen(
            self.server.command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        assert process.stdin is not None and process.stdout is not None
        incoming = process.stdin
        outgoing = cast(BufferedReader, process.stdout)

        def from_browser() -> None:
            try:
                while block := self.request.recv(65536):
                    incoming.write(block)
                    incoming.flush()
            except OSError:
                pass
            finally:
                incoming.close()

        upstream = Thread(target=from_browser, daemon=True)
        upstream.start()
        try:
            while block := outgoing.read1(65536):
                self.request.sendall(block)
        except OSError:
            pass
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                self.request.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            upstream.join(timeout=2)
            outgoing.close()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--port", type=int, default=8460)
    args = parser.parse_args()
    with LocalServer(args.port, args.project) as server:
        print(f"Sealed workbench available at http://127.0.0.1:{args.port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
