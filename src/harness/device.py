"""
adb-based helpers for the Android device/emulator: lifecycle, app reset,
and an independent ground-truth check of the real on-device inventory
state (used by the outcome classifier to detect falsely_completed runs --
the verifier's simulated Formula can say "done" while the physical app
never actually changed).
"""

import os
import re
import subprocess
import time

from . import config


def adb(*args, timeout=20, check=False):
    return subprocess.run(
        [config.ADB_BIN, *args], capture_output=True, text=True, timeout=timeout, check=check
    )


def wait_for_device(timeout=120):
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = adb("get-state", timeout=5)
        if r.returncode == 0 and r.stdout.strip() == "device":
            # get-state can return "device" a moment before boot actually
            # finishes; also gate on sys.boot_completed.
            r2 = adb("shell", "getprop", "sys.boot_completed", timeout=5)
            if r2.stdout.strip() == "1":
                return True
        time.sleep(1)
    return False


def is_emulator_running() -> bool:
    r = adb("devices", timeout=10)
    return any(
        line.startswith("emulator-") and "device" in line
        for line in r.stdout.splitlines()
    )


def install_apk(apk_path: str):
    return adb("install", "-r", apk_path, timeout=120)


def is_app_installed(package: str) -> bool:
    r = adb("shell", "pm", "list", "packages", package, timeout=15)
    return f"package:{package}" in r.stdout


def reset_app_state(package: str):
    """pm clear wipes the app's Room DB back to the empty state -- this
    is how trial independence is enforced against on-device state (the
    actual-DB side of the "driven_experience" confound; the verifier's
    own in-memory learning is already structurally off, see
    repo_guard.MUTABLE_RELATIVE_PATHS / config -- simulator.py hardcodes
    memory_save=memory_load=False)."""
    adb("shell", "pm", "clear", package, timeout=20)


def launch_app(package: str):
    adb("shell", "monkey", "-p", package, "-c", "android.intent.category.LAUNCHER", "1",
        timeout=15)
    time.sleep(1.5)


def force_stop_app(package: str):
    adb("shell", "am", "force-stop", package, timeout=15)


_IN_STOCK_RE = re.compile(r'text="[^"]*\bin stock"')


def count_inventory_rows(scratch_dir: str, tag: str = "check") -> int:
    """Ground-truth device check: dump the real UI and count rows that
    carry a "<N> in stock" label -- one per inventory item, independent
    of anything the verifier's simulated Formula believes."""
    os.makedirs(scratch_dir, exist_ok=True)
    device_path = "/sdcard/_harness_check.xml"
    local_path = os.path.join(scratch_dir, f"device_check_{tag}.xml")
    adb("shell", "uiautomator", "dump", device_path, timeout=20)
    adb("pull", device_path, local_path, timeout=20)
    if not os.path.isfile(local_path):
        return -1
    with open(local_path, "r", encoding="utf-8", errors="replace") as f:
        raw = f.read()
    return len(_IN_STOCK_RE.findall(raw))


_TEXT_ATTR_RE = re.compile(r'text="([^"]*)"')


def item_present(scratch_dir: str, item_name: str, tag: str = "check") -> bool:
    """True iff item_name appears as an inventory *list row* on Home --
    not just as text anywhere on screen.

    A naive `f'text="{item_name}"' in raw` substring check has a real
    false-positive: if the trial livelocked with the item's name still
    typed (but never saved) into the ItemEntry form's Item Name field,
    that EditText's text="Widget" matches too, even though the item was
    never actually added (caught empirically: device_rows_after came
    back 0 in every livelocked trial, yet this check still said True).
    Home's list rows render as three consecutive text nodes in document
    order -- name, "$<price>", "<N> in stock" (confirmed against a live
    dump) -- so require that exact adjacent triple instead of a bare
    substring match anywhere in the tree.
    """
    os.makedirs(scratch_dir, exist_ok=True)
    device_path = "/sdcard/_harness_check.xml"
    local_path = os.path.join(scratch_dir, f"device_check_{tag}.xml")
    adb("shell", "uiautomator", "dump", device_path, timeout=20)
    adb("pull", device_path, local_path, timeout=20)
    if not os.path.isfile(local_path):
        return False
    with open(local_path, "r", encoding="utf-8", errors="replace") as f:
        raw = f.read()
    texts = _TEXT_ATTR_RE.findall(raw)
    for i in range(len(texts) - 2):
        name, price, stock = texts[i], texts[i + 1], texts[i + 2]
        if name == item_name and price.startswith("$") and stock.endswith("in stock"):
            return True
    return False
