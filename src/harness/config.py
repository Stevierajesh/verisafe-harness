"""
Central configuration for the VeriSafeAgent harness.

Everything that points back into the VeriSafeAgent repo lives here so the
rest of the code never has to guess a path. The harness reads from that
repo (source, predicate JSON, .env) but is never supposed to write into it
except for the explicitly-managed, restored-on-exit ablation of the
predicate JSON (see ablation.py).
"""

import os

# The system under test. Treated as read-only except for the narrow,
# snapshot-restored predicate-JSON ablation in ablation.py.
VERISAFE_REPO = "/home/stevie/Desktop/theFuture/human-computer-interaction/VeriSafeAgent"

VERISAFE_VENV_PYTHON = os.path.join(VERISAFE_REPO, ".venv", "bin", "python")

# This harness's own root (the separate service directory).
HARNESS_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
RESULTS_DIR = os.path.join(HARNESS_ROOT, "results")

# Protocol constants (see mobile_app/emulator.py and
# verisafe_agent_core/verification_server.py in VeriSafeAgent).
SERVER_HOST = "127.0.0.1"
SERVER_PORT = 12345

# App under test.
APP_PACKAGE = "com.example.inventory"
APP_LAUNCHER_ACTIVITY = "com.example.inventory/.MainActivity"

PREDICATES_JSON_PATH = os.path.join(
    VERISAFE_REPO, "dataset", "predicates", f"{APP_PACKAGE}.json"
)
EXPERIENCE_MEMORY_PATH = os.path.join(
    VERISAFE_REPO,
    "verisafe_agent_core",
    "verisafe_agent_memory",
    f"{APP_PACKAGE}_experience.json",
)

# Default instruction used for the control / ablation trials. This mirrors
# the instruction actually used in VeriSafeAgent/history/inventory/* (a
# human-operated run that completed successfully), so a first end-to-end
# harness run is validated against a known-good flow rather than a novel one.
DEFAULT_INSTRUCTION = (
    "Add a new inventory item with the name 'Widget', price of 0.00, "
    "and quantity of 50 units."
)

# Android tooling.
ANDROID_HOME = os.environ.get("ANDROID_HOME", os.path.expanduser("~/Android/Sdk"))
EMULATOR_BIN = os.path.join(ANDROID_HOME, "emulator", "emulator")
ADB_BIN = os.path.join(ANDROID_HOME, "platform-tools", "adb")
if not os.path.isfile(ADB_BIN):
    ADB_BIN = "adb"  # fall back to PATH

APK_PATH = (
    "/home/stevie/Desktop/theFuture/human-computer-interaction/"
    "basic-android-kotlin-compose-training-inventory-app/app/build/outputs/"
    "apk/debug/app-debug.apk"
)

# gpt-4o pricing, USD per 1M tokens (as of this harness's authoring date).
# Used only for a rough cost estimate in the report -- not billing-accurate.
GPT4O_PRICE_PER_1M_INPUT = 2.50
GPT4O_PRICE_PER_1M_CACHED_INPUT = 1.25
GPT4O_PRICE_PER_1M_OUTPUT = 10.00
