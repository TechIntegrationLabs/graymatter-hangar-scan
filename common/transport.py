"""ZeroMQ REQ/REP transport carrying contracts codec frames. Shared by sim and controller."""
from __future__ import annotations

from typing import Any

import zmq

from contracts.codec import decode, encode

DEFAULT_TIMEOUT_MS = 30 * 60 * 1000  # a single 787 capture can take minutes of wall time


class Client:
    def __init__(self, endpoint: str, timeout_ms: int = DEFAULT_TIMEOUT_MS):
        self.ctx = zmq.Context.instance()
        self.sock = self.ctx.socket(zmq.REQ)
        self.sock.setsockopt(zmq.RCVTIMEO, timeout_ms)
        self.sock.setsockopt(zmq.LINGER, 0)
        self.sock.connect(endpoint)

    def call(self, msg: Any) -> Any:
        self.sock.send(encode(msg))
        return decode(self.sock.recv())

    def close(self):
        self.sock.close()


class Server:
    def __init__(self, endpoint: str):
        self.ctx = zmq.Context.instance()
        self.sock = self.ctx.socket(zmq.REP)
        self.sock.setsockopt(zmq.LINGER, 0)
        self.sock.bind(endpoint)

    def recv(self) -> Any:
        return decode(self.sock.recv())

    def send(self, msg: Any) -> None:
        self.sock.send(encode(msg))

    def close(self):
        self.sock.close()
