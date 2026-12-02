"""Capture real app updateState messages through the app's VSA socket client."""

import json
from pathlib import Path
import socket
import sys
import threading


HOST = "0.0.0.0"
PORT = 12345
OUTPUT = Path(sys.argv[1])
OUTPUT.parent.mkdir(parents=True, exist_ok=True)
write_lock = threading.Lock()
connection = None


def record(value):
    line = json.dumps(value, sort_keys=True)
    with write_lock:
        with OUTPUT.open("a", encoding="utf-8") as stream:
            stream.write(line + "\n")
            stream.flush()
    print(line, flush=True)


def receive_messages(client):
    for line in client.makefile("r", encoding="utf-8"):
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            record({"kind": "invalid_json", "line": line.rstrip("\n")})
            continue
        record({"kind": "app_message", "payload": payload})


with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((HOST, PORT))
    server.listen(1)
    print(f"LISTENING {HOST}:{PORT}", flush=True)
    connection, address = server.accept()
    connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    record({"kind": "connected", "peer": list(address)})
    connection.sendall(b'{"Agent_Control":false}\n')
    receiver = threading.Thread(target=receive_messages, args=(connection,), daemon=True)
    receiver.start()
    print("CONNECTED; commands are control true, control false, quit", flush=True)
    try:
        for command in sys.stdin:
            command = command.strip()
            if command in ("control true", "control false"):
                enabled = command.endswith("true")
                connection.sendall(json.dumps({"Agent_Control": enabled}).encode() + b"\n")
                record({"kind": "server_control", "agent_control": enabled})
            elif command == "quit":
                break
            elif command:
                print("unknown command", flush=True)
    finally:
        try:
            connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        connection.close()
