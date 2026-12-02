"""Make one isolated, reversible Android report-builder projection variant."""

import argparse
from pathlib import Path


MODES = {
    "full", "stock_positive", "price_band_10_19_99",
    "drop_selected_identity", "identity_presence", "irrelevant_price_coarse",
    "price_band_stock_positive", "contradict_quantity",
}

parser = argparse.ArgumentParser()
parser.add_argument("worktree", type=Path)
parser.add_argument("projection", choices=sorted(MODES))
args = parser.parse_args()
source_root = args.worktree / "app/src/main/java/com/example/inventory/vsa"
reports_path = source_root / "VsaReports.kt"
client_path = source_root / "VsaClient.kt"
reports = reports_path.read_text()
client = client_path.read_text()

if "fun project(updates: JSONArray)" not in reports:
    marker = "    /** Which screen is showing. Reported on navigation, which gates nothing. */"
    helper = '''    /** Temporary Step 7 app-side report projection; analyzer code is untouched. */
    fun project(updates: JSONArray): JSONArray {
        val result = JSONArray()
        for (index in 0 until updates.length()) {
            val original = updates.getJSONObject(index)
            val predicate = original.getString("Predicate")
            val fields = original.keys().asSequence()
                .filter { it != "Predicate" }
                .associateWith { original.getString(it) }
                .toMutableMap()
            var outputPredicate = predicate

            when ("__PROJECTION__") {
                "identity_presence" -> {
                    when (predicate) {
                        "SelectedItem" -> {
                            outputPredicate = "SelectedItemSummary"
                            fields.clear()
                            fields["selection_exists"] = "true"
                        }
                        "InventoryItem" -> {
                            outputPredicate = "SelectedItemSummary"
                            val price = fields["item_price"]
                            val quantity = fields["item_quantity"]
                            fields.clear()
                            fields["selection_exists"] = "true"
                            if (price != null) fields["item_price"] = price
                            if (quantity != null) fields["item_quantity"] = quantity
                        }
                        "ItemEdit" -> {
                            outputPredicate = "PendingEditSummary"
                            fields.remove("target_item_name")
                            fields["target_exists"] = "true"
                        }
                        "InventoryAction" -> {
                            outputPredicate = "InventoryActionSummary"
                            fields.remove("target_item_name")
                            fields["target_exists"] = "true"
                        }
                    }
                }
                "drop_selected_identity" -> if (predicate == "SelectedItem") {
                    fields.remove("selected_item_name")
                }
                "stock_positive" -> if (predicate == "InventoryItem") {
                    fields["item_quantity"]?.let { fields["item_quantity"] = if (it.toDouble() > 0.0) "1" else "0" }
                }
                "price_band_10_19_99" -> if (predicate == "ItemEdit") {
                    fields["input_item_price"]?.let {
                        val value = it.toDouble()
                        if (value >= 10.0 && value <= 19.99) fields["input_item_price"] = "10.00"
                    }
                }
                "price_band_stock_positive" -> {
                    if (predicate == "ItemEdit") {
                        fields["input_item_price"]?.let {
                            val value = it.toDouble()
                            if (value >= 10.0 && value <= 19.99) fields["input_item_price"] = "10.00"
                        }
                        fields["input_item_quantity"]?.let { fields["input_item_quantity"] = if (it.toDouble() > 0.0) "1" else "0" }
                    }
                    if (predicate == "InventoryItem") {
                        fields["item_quantity"]?.let { fields["item_quantity"] = if (it.toDouble() > 0.0) "1" else "0" }
                    }
                }
                "irrelevant_price_coarse" -> if (predicate == "InventoryItem") {
                    fields["item_price"]?.let { fields["item_price"] = ((it.toDouble() / 10.0).toInt() * 10).toString() + ".00" }
                }
                "contradict_quantity" -> if (predicate == "InventoryItem") {
                    fields["item_quantity"] = "-1"
                }
            }

            if (fields.isNotEmpty()) {
                val transformed = org.json.JSONObject().put("Predicate", outputPredicate)
                fields.forEach { (name, value) -> transformed.put(name, value) }
                result.put(transformed)
            }
        }
        return result
    }

'''.replace("__PROJECTION__", args.projection)
    if marker not in reports:
        raise SystemExit("VsaReports insertion point not found")
    reports = reports.replace(marker, helper + marker, 1)
else:
    import re
    reports = re.sub(
        r'when \("[^"\n]+"\) \{',
        f'when ("{args.projection}") {{',
        reports,
        count=1,
    )

needle = "stateManager.updateState(updates)"
if needle in client:
    client = client.replace(needle, "stateManager.updateState(VsaReports.project(updates))", 1)
elif "stateManager.updateState(VsaReports.project(updates))" not in client:
    raise SystemExit("VsaClient updateState call not found")

reports_path.write_text(reports)
client_path.write_text(client)
print(f"Applied temporary app report projection: {args.projection}")
