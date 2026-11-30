"""
Low-level socket client for the VeriSafe verification server's
line-delimited JSON protocol.

This replaces mobile_app/emulator.py (a Tkinter GUI where a human typed in
predicate updates by hand). The wire protocol itself is unchanged:

    Server -> Client (one JSON object per line, "\\n" terminated):
        {"Agent_Control": bool}
        {"appName": "<package>"}
        {"Action_Verified": bool}
        {"Action": {"type": "click", "index": 6, ...}}

    Client -> Server:
        {"type": "updateState", "appName": "<package>", "updates": [...]}
        (updates == [] is the "No Update" signal)

See VeriSafeAgent/mobile_app/emulator.py and
VeriSafeAgent/verisafe_agent_core/verification_server.py for the reference
implementation this was reverse-engineered from.
"""

import json
import socket
import threading
import time
from dataclasses import dataclass, field
from queue import Queue, Empty
from typing import Optional


class ProtocolError(Exception):
    pass


@dataclass
class ServerMessage:
    kind: str  # "Agent_Control" | "appName" | "Action_Verified" | "Action" | "unknown"
    raw: dict
    received_at: float = field(default_factory=time.time)


class ProtocolClient:
    """Thin, blocking-friendly wrapper around the TCP socket.

    A background thread reads the socket and pushes parsed ServerMessage
    objects onto a queue; the caller drains the queue with next_message().
    This mirrors what the Tk GUI's receive_loop() does, minus the UI.
    """

    def __init__(self, host: str, port: int, connect_timeout: float = 30.0):
        self.host = host
        self.port = port
        self.sock: Optional[socket.socket] = None
        self.connected = False
        self._queue: "Queue[Optional[ServerMessage]]" = Queue()
        self._reader_thread: Optional[threading.Thread] = None
        self._connect_timeout = connect_timeout
        self._closed = False

    def connect(self):
        """Retry-connect to the verification server.

        simulator.py opens the listening socket itself (VeriSafeServer.
        server_open -> server.accept()) only after it has finished loading
        the emulator/app, so the client side has to poll until the port is
        actually accepting connections.
        """
        deadline = time.time() + self._connect_timeout
        last_err = None
        while time.time() < deadline:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(5.0)
                s.connect((self.host, self.port))
                s.settimeout(None)
                self.sock = s
                self.connected = True
                self._reader_thread = threading.Thread(
                    target=self._receive_loop, daemon=True
                )
                self._reader_thread.start()
                return
            except OSError as e:
                last_err = e
                time.sleep(0.5)
        raise ProtocolError(
            f"Could not connect to {self.host}:{self.port} within "
            f"{self._connect_timeout}s: {last_err}"
        )

    def _receive_loop(self):
        buf = b""
        while self.connected:
            try:
                chunk = self.sock.recv(4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                line = line.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line.decode("utf-8", errors="replace"))
                except json.JSONDecodeError:
                    continue
                kind = "unknown"
                for key in ("Agent_Control", "appName", "Action_Verified", "Action"):
                    if key in data:
                        kind = key
                        break
                self._queue.put(ServerMessage(kind=kind, raw=data))
        self.connected = False
        # Sentinel: tells next_message() the stream ended (EOF == the
        # subprocess closed the connection, i.e. it exited).
        self._queue.put(None)

    def next_message(self, timeout: Optional[float] = None) -> Optional[ServerMessage]:
        """Returns the next ServerMessage, or None if the connection closed.

        Raises queue.Empty's TimeoutError-equivalent (returns a special
        marker) if timeout elapses with nothing available -- callers that
        pass a timeout must check for the _TIMEOUT sentinel.
        """
        try:
            return self._queue.get(timeout=timeout)
        except Empty:
            return _TIMEOUT

    def send_update(self, app_name: str, updates: list):
        msg = {"type": "updateState", "appName": app_name, "updates": updates}
        payload = (json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8")
        if not self.connected or self.sock is None:
            raise ProtocolError("send_update called while not connected")
        self.sock.sendall(payload)

    def close(self):
        self._closed = True
        self.connected = False
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass


class _TimeoutSentinel:
    def __repr__(self):
        return "<TIMEOUT>"


_TIMEOUT = _TimeoutSentinel()
