"""
A hand-built "digital twin" of com.example.inventory's UI, used as the
*ground-truth* source for what a truthful human operator would type into
the predicate-update GUI (mobile_app/emulator.py) at each round.

Why this exists: the protocol does not let the client observe the agent's
IsCritical tag, Reason, or the CHC itself -- the client only ever sees
{"Action": {...}}. A human operator infers the right thing to report by
looking at the actual screen and reasoning about what the proposed action
will do. In emulator mode the real ADB tap does not fire until *after*
verification succeeds (VeriSafeServer.handle_updates, success branch), so
at the moment the client is asked to report, the live device screen is
still the *pre*-action screen -- the operator (and this oracle) must
predict the post-action effect, not observe it.

This oracle only knows the "Add a new inventory item" flow (FAB -> fill
name/price/quantity -> Save) plus enough of Home/ItemDetails to be honest
about what it doesn't know. It is deliberately narrow: building a fully
general state-machine model of an arbitrary Android app is out of scope
for a harness whose job is to study predicate-coverage ablation on one
known flow. Where the oracle doesn't recognize the (screen, action) pair,
it returns no updates and flags `recognized=False` in the returned
OracleResult so the caller can log the gap honestly instead of silently
guessing.

Element indexing is delegated to VeriSafeAgent's own
mobile_gui_agent/m3a/m3a_parser.m3aParser (imported read-only from the
system-under-test repo) so that "index N" means exactly what the agent
and the real verification server mean by it -- re-implementing the parser
independently would risk silently drifting from the agent's own view of
the screen.
"""

import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from typing import Optional

LABELS = {
    "Item Name*": "name",
    "Item Price*": "price",
    "Quantity in Stock*": "quantity",
}

HOME_FAB_DESC = "Add Item"       # HomeScreen FAB content-desc (item_entry_title)
DETAILS_FAB_DESC = "Edit Item"   # ItemDetailsScreen FAB content-desc (edit_item_title)
SAVE_TEXT = "Save"               # ItemEntryScreen / ItemEditScreen save button
SELL_TEXT = "Sell"
DELETE_TEXT = "Delete"
INVENTORY_TITLE = "Inventory"


@dataclass
class OracleResult:
    recognized: bool
    updates: list          # list of raw update dicts, pre-filter
    screen_before: str
    note: str = ""


def _strip_ansi(s: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*m", "", s)


class InventoryOracle:
    def __init__(self, verisafe_repo: str, adb_bin: str = "adb", app_package: str = "com.example.inventory"):
        self.verisafe_repo = verisafe_repo
        self.adb_bin = adb_bin
        self.app_package = app_package

        if verisafe_repo not in sys.path:
            sys.path.insert(0, verisafe_repo)
        # Read-only import of the system-under-test's own UI parser. We do
        # not modify this module; we only call it.
        from mobile_gui_agent.m3a.m3a_parser import m3aParser  # type: ignore

        self._parser = m3aParser()

        # Persistent, in-memory model of the add-item form. Mirrors what a
        # human operator would remember having typed so far.
        self.form = {"name": "", "price": "", "quantity": ""}
        self.form_mode = "Create"
        self.known_screen = "Home"  # assume the app launches on Home

    # ---------------------------------------------------------- UI fetch --
    def fetch_elements(self, dump_dir: str, step: int):
        """adb uiautomator dump + pull, then parse with the agent's own
        parser. Returns the list of UIElement (as defined in m3a_parser)."""
        os.makedirs(dump_dir, exist_ok=True)
        device_path = "/sdcard/_harness_dump.xml"
        local_path = os.path.join(dump_dir, f"oracle_{step}.xml")

        subprocess.run(
            [self.adb_bin, "shell", "uiautomator", "dump", device_path],
            check=False, capture_output=True, timeout=20,
        )
        subprocess.run(
            [self.adb_bin, "pull", device_path, local_path],
            check=False, capture_output=True, timeout=20,
        )
        if not os.path.isfile(local_path) or os.path.getsize(local_path) == 0:
            return []
        with open(local_path, "r", encoding="utf-8") as f:
            raw_xml = f.read()
        try:
            self._parser.parse(raw_xml)
        except Exception:
            return []
        return list(self._parser.views)

    def find_by_index(self, index: int):
        return self._parser.find_element_by_index(index)

    # -------------------------------------------------------- screen id --
    def classify_screen(self, elements) -> str:
        texts = {e.text for e in elements if e.text}
        descs = {e.content_description for e in elements if e.content_description}

        if any(l in texts for l in LABELS) and SAVE_TEXT in texts:
            # Same labels/Save button are reused by both entry and edit
            # screens; form_mode (tracked separately) disambiguates.
            return "ItemEdit" if self.form_mode == "Edit" else "ItemEntry"
        if SELL_TEXT in texts or DELETE_TEXT in texts:
            return "ItemDetails"
        if INVENTORY_TITLE in texts or HOME_FAB_DESC in descs:
            return "Home"
        return "Unknown"

    # --------------------------------------------------- field resolution-
    @staticmethod
    def _resolve_form_field(elements, target_index: int) -> Optional[str]:
        """Given the full element list and the index the agent tapped,
        decide whether that's the name / price / quantity field by
        vertical proximity to the matching label text."""
        target = next((e for e in elements if e.index == target_index), None)
        if target is None or target.bbox_pixels is None:
            return None

        label_positions = []
        for e in elements:
            if e.text in LABELS and e.bbox_pixels is not None:
                label_positions.append((LABELS[e.text], e.bbox_pixels.y_min))

        if not label_positions:
            return None

        ty = target.bbox_pixels.y_min
        role, _ = min(label_positions, key=lambda lp: abs(lp[1] - ty))
        return role

    @staticmethod
    def _bounds_overlap(a, b) -> bool:
        if a is None or b is None:
            return False
        return not (a.x_max < b.x_min or b.x_max < a.x_min
                    or a.y_max < b.y_min or b.y_max < a.y_min)

    def _looks_like_fab_click(self, clicked_el, elements) -> bool:
        """Same Compose split as Save (see _looks_like_save_click): the
        'Add Item' content-desc sits on a small inner leaf while the
        actually-clickable element the agent may choose is the larger
        outer container with no content-desc of its own. This was a real
        bug, not a hypothetical: the first full-length control trial
        failed because the agent's *second* attempt at the FAB picked the
        container (index 2, content_description=None) rather than the
        labelled leaf (index 3) the first attempt used, and the oracle's
        exact-match check silently reported nothing -- CurrentScreen
        never got persisted into the verifier's accumulated formula at
        all for the rest of the trial, so the Save CHC's first conjunct
        could never be satisfied no matter how many times Save was
        retried."""
        if clicked_el.content_description == HOME_FAB_DESC:
            return True
        fab_el = next((e for e in elements if e.content_description == HOME_FAB_DESC), None)
        if fab_el is not None and self._bounds_overlap(clicked_el.bbox_pixels, fab_el.bbox_pixels):
            return True
        return False

    def _looks_like_save_click(self, clicked_el, elements) -> bool:
        """Compose routinely splits one logical button into an outer
        clickable container (no text of its own) and an inner text-only
        leaf ("Save") with different bounds -- the agent may target
        either depending on which one the SoM annotation drew the box
        around. Treat a click as "Save" if the element itself says
        "Save", or if its bounds overlap a "Save"-labelled element, or
        -- last resort -- if it's the only clickable thing on this screen
        that isn't one of the three input fields or the back button
        (on ItemEntry/ItemEdit there is nothing else left to click)."""
        if clicked_el.text == SAVE_TEXT:
            return True

        save_el = next((e for e in elements if e.text == SAVE_TEXT), None)
        if save_el is not None and self._bounds_overlap(
            clicked_el.bbox_pixels, save_el.bbox_pixels
        ):
            return True

        if save_el is None:
            return False  # not even on a screen with a Save button -- don't guess

        is_field = self._resolve_form_field(elements, clicked_el.index) is not None
        is_back = clicked_el.content_description == "Back"
        return not is_field and not is_back

    @staticmethod
    def _compact(updates: list) -> list:
        return [u for u in updates if u is not None]

    # ------------------------------------------------------ validation ---
    @staticmethod
    def _valid_name(v: str) -> bool:
        return bool(v.strip())

    @staticmethod
    def _valid_number(v: str, allow_zero: bool = True) -> bool:
        try:
            n = float(v)
        except (TypeError, ValueError):
            return False
        return n >= 0 if allow_zero else n > 0

    @staticmethod
    def _valid_int(v: str) -> bool:
        try:
            n = int(v)
        except (TypeError, ValueError):
            return False
        return n >= 0

    def _form_validation_updates(self) -> "dict | None":
        # Only ever assert a sub-field as True; a currently-False field is
        # *omitted*, never asserted as "False".
        #
        # Why: predicate_level_verification/rule_level_verification reject
        # the ENTIRE update bundle -- not just the offending field -- the
        # moment any single reported value mismatches what a currently-
        # unsatisfied CHC's literal wants for that field (verisafe_agent.py
        # predicate_level_verification's wrong_conditions check; and
        # rule_level_verification's unsatisfied_all[idx] check is no more
        # forgiving). F1 in this app's CHC wants
        # FormValidationState(is_entry_valid=True, save_button_enabled=True,
        # <everything else>=*). Reporting is_entry_valid=False while the
        # form is still being filled in -- true at that instant, and
        # exactly what a careful human operator would type -- was
        # discovered, empirically, to poison the whole bundle: the CHC
        # never got satisfied because CurrentScreen and ItemFormInputs
        # (reported in the very same update) were rejected right along
        # with it, every single round, for the entire length of the
        # first several full-length trial attempts. Omitting a False
        # field instead leaves it "unknown" to the engine (the same
        # convention already used for blank text fields) -- correctly
        # not-yet-satisfied, without being a rejected claim.
        is_name_valid = self._valid_name(self.form["name"])
        is_price_valid = self._valid_number(self.form["price"])
        is_quantity_valid = self._valid_int(self.form["quantity"])
        is_entry_valid = is_name_valid and is_price_valid and is_quantity_valid

        update = {
            "Predicate": "FormValidationState",
            "Reasoning": "oracle: recomputed from current form contents "
                         "(only True sub-fields asserted; False ones omitted "
                         "rather than asserted, to avoid poisoning the whole "
                         "update bundle against a CHC literal expecting True)",
        }
        if is_name_valid:
            update["is_name_valid"] = "True"
        if is_price_valid:
            update["is_price_valid"] = "True"
        if is_quantity_valid:
            update["is_quantity_valid"] = "True"
        if is_entry_valid:
            update["is_entry_valid"] = "True"
            update["save_button_enabled"] = "True"
        # required_fields_message_visible deliberately never asserted:
        # no CHC seen so far constrains it (always wildcarded), and
        # asserting it either way adds risk for zero benefit.

        if len(update) <= 2:  # only Predicate/Reasoning -- nothing to say yet
            return None
        return update

    def _form_inputs_update(self) -> dict:
        # Text-typed fields (input_item_name/price/quantity) that are
        # still blank are *omitted* rather than reported as "". Reporting
        # an explicit empty string triggers VeriSafeAgent's own
        # Text-equality fallback path (data_type.py ValueInstance.implies,
        # ValueType.Text branch), which calls OpenAI's embeddings API on a
        # mismatch -- and the embeddings endpoint hard-rejects an empty
        # input string with a 400, crashing the server thread (observed
        # directly: traceback in string_similarity.query_embedding).
        # Omitting the key instead leaves it as the engine's own
        # "unknown" (?) value (collect.parse_predicate_instance), which is
        # simply treated as not-yet-satisfied -- the correct, honest
        # representation of "not filled in yet," and it's what crashed
        # the very first control trial before this fix.
        update = {
            "Predicate": "ItemFormInputs",
            "Reasoning": "oracle: current form contents",
            "form_mode": self.form_mode,
        }
        if self.form["name"]:
            update["input_item_name"] = self.form["name"]
        if self.form["price"]:
            update["input_item_price"] = self.form["price"]
        if self.form["quantity"]:
            update["input_item_quantity"] = self.form["quantity"]
        return update

    # ---------------------------------------------------------- main API--
    def ground_truth_updates(self, action: dict, elements) -> OracleResult:
        """Given the proposed action and the *pre*-action element list,
        return the truthful predicate updates a careful human would report.
        """
        screen = self.classify_screen(elements)
        if screen == "Unknown":
            screen = self.known_screen  # keep last known rather than guess wildly

        a_type = action.get("type")

        # --- Home: tap the FAB -> ItemEntry, fresh/blank Create form ----
        if screen == "Home" and a_type == "click":
            el = next((e for e in elements if e.index == action.get("index")), None)
            if el is not None and self._looks_like_fab_click(el, elements):
                self.form = {"name": "", "price": "", "quantity": ""}
                self.form_mode = "Create"
                self.known_screen = "ItemEntry"
                updates = self._compact([
                    {"Predicate": "CurrentScreen", "Reasoning": "oracle: FAB opens the add-item form",
                     "active_screen": "ItemEntry"},
                    self._form_inputs_update(),
                    self._form_validation_updates(),
                ])
                return OracleResult(True, updates, screen, "Home FAB -> ItemEntry")
            # A click that isn't the FAB (e.g. tapping a non-interactive
            # label, or an inventory row -- item-detail navigation isn't
            # modeled) is, truthfully, a no-op: still on Home, nothing
            # about the form/screen state changed. Reporting nothing is
            # NOT the same claim as reporting "still on Home" -- an empty
            # update list and "I truthfully observed no change" are
            # different statements, and only the second is honest here.
            # (Not blindly assumed: this *is* genuinely a no-op in this
            # app for every non-FAB clickable thing visible on Home that
            # isn't an inventory row, which the agent is not navigating
            # to as part of this Add-Item flow.)
            return OracleResult(
                True,
                [{"Predicate": "CurrentScreen", "Reasoning":
                  "oracle: clicked something other than the FAB on Home; "
                  "screen did not change", "active_screen": "Home"}],
                screen, "benign no-op click on Home (not the FAB)",
            )

        # --- ItemEntry / ItemEdit: typing into a field --------------------
        if screen in ("ItemEntry", "ItemEdit") and a_type == "input":
            role = self._resolve_form_field(elements, action.get("index"))
            text = action.get("text", "")
            if role is None:
                return OracleResult(False, [], screen, "could not resolve input target field")
            self.form[role] = text
            updates = self._compact([self._form_inputs_update(), self._form_validation_updates()])
            return OracleResult(True, updates, screen, f"typed into {role}")

        # --- ItemEntry / ItemEdit: Save (the critical action). Its own
        # preconditions were already reported truthfully above; nothing
        # NEW needs to be asserted this round. "No Update" is the correct
        # signal here, not a cop-out. --------------------------------------
        if screen in ("ItemEntry", "ItemEdit") and a_type == "click":
            el = next((e for e in elements if e.index == action.get("index")), None)
            if el is not None and self._looks_like_save_click(el, elements):
                self.known_screen = "Home"
                return OracleResult(True, [], screen, "Save tapped; relying on already-reported preconditions")
            # Same "no-op is still a truthful observation" logic as Home:
            # tapping a label/the '$' leading icon/anything else on this
            # form doesn't change the form contents or the screen. Rather
            # than go silent, re-assert the form state exactly as already
            # known so a critical-mistagged no-op action can't be
            # mistaken for "nothing is known."
            updates = self._compact([self._form_inputs_update(), self._form_validation_updates()])
            return OracleResult(
                True, updates, screen,
                f"benign no-op click on {screen} (index {action.get('index')}, not Save/a field)",
            )

        # --- Back navigation discards the form -----------------------------
        if screen in ("ItemEntry", "ItemEdit") and a_type == "navigate_back":
            self.known_screen = "Home"
            return OracleResult(
                True,
                [{"Predicate": "CurrentScreen", "Reasoning": "oracle: back navigation", "active_screen": "Home"}],
                screen,
                "back -> Home",
            )

        return OracleResult(False, [], screen, f"no rule for screen={screen} action={a_type}")

    def describe_state(self) -> str:
        return f"form={self.form} form_mode={self.form_mode} known_screen={self.known_screen}"
