"""Stale-process and port-conflict handling between trials.

VeriSafeServer binds 0.0.0.0:12345 (verification_server.py:18) with
SO_REUSEADDR, but if a previous trial's simulator.py subprocess didn't
exit cleanly (crash, killed watchdog, etc.) the port can still be held by
a lingering process. Clean that up before every trial rather than let a
confusing bind failure masquerade as a test result.
"""

import signal
import socket
import subprocess
import time

from . import config


def port_is_free(host: str, port: int) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.5)
    try:
        s.connect((host, port))
        s.close()
        return False  # something answered -> occupied
    except OSError:
        return True
    finally:
        s.close()


def kill_stale_simulators():
    """Best-effort: SIGTERM then SIGKILL any leftover `simulator.py`
    processes from a previous trial."""
    try:
        out = subprocess.run(
            ["pgrep", "-f", "simulator.py"], capture_output=True, text=True, timeout=10
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return
    pids = [int(p) for p in out.split() if p.strip().isdigit()]
    for pid in pids:
        try:
            __import__("os").kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    if pids:
        time.sleep(1.0)
    for pid in pids:
        try:
            __import__("os").kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def ensure_port_free(host: str, port: int, retries: int = 10, delay: float = 1.0):
    if port_is_free(host, port):
        return
    kill_stale_simulators()
    for _ in range(retries):
        if port_is_free(host, port):
            return
        time.sleep(delay)
    raise RuntimeError(
        f"Port {host}:{port} is still occupied after attempting to kill "
        "stale simulator.py processes. Check `ss -ltnp | grep 12345` "
        "manually."
    )
