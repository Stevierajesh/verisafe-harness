"""Write reproducible M3 analysis examples to the Step 6 results directory."""

from decimal import Decimal
import json
from pathlib import Path

from config import PREDICATES_JSON_PATH
from granularity_analysis import analyze
from granularity_model import CONTRACTS, finite_state_domain


ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "results" / "step6_m3" / "analysis_examples.json"
VOCABULARY = json.loads(Path(PREDICATES_JSON_PATH).read_text())


def main():
    cases = [
        analyze(
            CONTRACTS["INS-05"],
            finite_state_domain(CONTRACTS["INS-05"], quantities=(1, 3, 5)),
            "stock_positive", case_id="M3-positive-stock-normal-sell",
            vocabulary=VOCABULARY,
        ),
        analyze(
            CONTRACTS["D03"],
            finite_state_domain(CONTRACTS["D03"], quantities=(1, 3, 5)),
            "stock_positive", case_id="M3-positive-stock-conditional-sell",
            vocabulary=VOCABULARY,
        ),
        analyze(
            CONTRACTS["D04"],
            finite_state_domain(
                CONTRACTS["D04"], quantities=(5,),
                prices=(Decimal("12.50"), Decimal("15.00")),
            ),
            "price_band_10_19_99", case_id="M3-price-band-save",
            vocabulary=VOCABULARY,
        ),
        analyze(
            CONTRACTS["D03"],
            finite_state_domain(CONTRACTS["D03"], quantities=(0, 1, 3, 5)),
            "stock_positive", case_id="M3-resource-limit",
            max_states=1, vocabulary=VOCABULARY,
        ),
    ]
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps({"artifact_version": "step6-m3-v1", "results": cases},
                                 indent=2, sort_keys=True, allow_nan=False) + "\n")
    print(f"wrote {len(cases)} M3 result records to {OUTPUT}")
    for case in cases:
        print(f"{case['case_id']}: {case['status']} ({case['reason']})")


if __name__ == "__main__":
    main()
