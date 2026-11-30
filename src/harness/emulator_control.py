"""
Android emulator lifecycle. Per the task brief: if no AVD exists, do not
create one unattended -- just say so and let the harness work against a
user-started emulator. If an AVD *does* exist (checked at import time by
the caller via list_avds()), the harness can launch/stop a headless
instance of it itself.

adbEnv.load_env() (VeriSafeAgent/env/adb/adb_env.py) also tries to launch
its own emulator, but with a hardcoded macOS path
("~/Library/Android/sdk/emulator/emulator ... -avd AgentEmulator") that
does not exist on this machine. That subprocess call fails harmlessly
(os.system just gets a nonzero exit, the code never checks the return
code), after which adbEnv.load_env() busy-polls
`adb shell getprop sys.boot_completed` -- which returns "1" immediately
if an emulator the harness launched is already up. So the harness must
always have booted + unlocked the device *before* starting simulator.py.
"""

import subprocess
import time

from . import config
from . import device


def list_avds() -> list:
    try:
        r = subprocess.run(
            [config.EMULATOR_BIN, "-list-avds"],
            capture_output=True, text=True, timeout=20,
        )
        return [l.strip() for l in r.stdout.splitlines() if l.strip()]
    except (OSError, subprocess.TimeoutExpired):
        return []


class EmulatorHandle:
    """Tracks whether *this* harness process started the emulator, so
    teardown only stops what it started -- a user-started emulator left
    running across trials is intentional and must survive the harness
    exiting."""

    def __init__(self):
        self.process = None
        self.started_by_us = False

    def ensure_running(self, avd_name: str, boot_timeout=180):
        if device.is_emulator_running():
            if device.wait_for_device(timeout=30):
                return
        avds = list_avds()
        if avd_name not in avds:
            raise RuntimeError(
                f"AVD '{avd_name}' not found (available: {avds}). No "
                "emulator is running either. Start one yourself "
                f"(`emulator -avd <name>`) or create '{avd_name}' in "
                "Android Studio / `avdmanager`, then re-run."
            )
        self.process = subprocess.Popen(
            [config.EMULATOR_BIN, "-avd", avd_name, "-no-window", "-no-audio",
             "-no-boot-anim", "-gpu", "swiftshader_indirect"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        self.started_by_us = True
        if not device.wait_for_device(timeout=boot_timeout):
            raise RuntimeError("Emulator did not finish booting in time.")
        time.sleep(2)  # let the launcher settle before installing/launching apps

    def stop_if_we_started_it(self):
        if self.started_by_us and self.process is not None:
            device.adb("emu", "kill", timeout=10)
            try:
                self.process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                self.process.kill()
            self.started_by_us = False
            self.process = None
