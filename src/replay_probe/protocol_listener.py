"""
Minimal stand-in for VeriSafeServer, used to verify the app-side
instrumentation in isolation.

Speaks the same framing as verisafe_agent_core/verification_server.py:
line-delimited JSON over TCP on port 12345. It does no verification — it
prints whatever the app sends and can be told to flip Agent_Control and
Action_Verified, which is enough to exercise all three branches of VsaGuard.

Usage:
    python protocol_listener.py            # observe only
    python protocol_listener.py --verify   # approve the first action received
"""

import argparse
import json
import socket
import sys
import threading
import time

HOST = "0.0.0.0"
PORT = 12345


def readline(conn):
    buf = b""
    while True:
        try:
            ch = conn.recv(1)
        except OSError:
            return None
        if not ch:
            return None
        buf += ch
        if ch == b"\n":
            return buf.strip().decode()


def send(conn, obj):
    conn.sendall((json.dumps(obj) + "\n").encode())
    print(f"  -> sent {obj}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--verify", action="store_true",
                    help="send Action_Verified=true after the first update")
    ap.add_argument("--manual-control", action="store_true",
                    help="send Agent_Control=true when Enter is pressed")
    args = ap.parse_args()

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((HOST, PORT))
    srv.listen(1)
    print(f"listening on {HOST}:{PORT} — waiting for the app", flush=True)

    conn, addr = srv.accept()
    print(f"CONNECTED from {addr}", flush=True)

    # The app only reports state once the agent claims control, so this flag
    # is what moves VsaGuard out of its pass-through branch.
    if args.manual_control:
        def activate():
            print("press Enter to activate Agent_Control", flush=True)
            if sys.stdin.readline():
                send(conn, {"Agent_Control": True})
        threading.Thread(target=activate, daemon=True).start()
    else:
        time.sleep(0.3)
        send(conn, {"Agent_Control": True})

    count = 0
    while True:
        line = readline(conn)
        if line is None:
            print("client disconnected", flush=True)
            break
        count += 1
        try:
            msg = json.loads(line)
            print(f"\n[{count}] type={msg.get('type')} app={msg.get('appName')}", flush=True)
            for upd in msg.get("updates", []):
                name = upd.pop("Predicate", upd.pop("stateName", "?"))
                print(f"      {name}: {upd}", flush=True)
            if args.verify and count == 1:
                send(conn, {"Action_Verified": True})
        except json.JSONDecodeError:
            print(f"[{count}] NON-JSON: {line!r}", flush=True)


if __name__ == "__main__":
    main()
