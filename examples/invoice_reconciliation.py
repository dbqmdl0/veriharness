"""Clean-Room Example 3: B2B Invoice Extraction Guard + Atomic Batch Reconciliation."""
from __future__ import annotations

from decimal import Decimal

from veriharness import ContractGate, DecimalRule, ExtractionGuard, FieldRule


def run_example() -> dict:
    source_doc = (
        "Synthetic Vendor Statement #8821. Approved approver: maya.lin. "
        "Line 1: Cloud Storage Fee 420.50 USD. Line 2: Support Retainer 1500.00 USD."
    )
    guard = ExtractionGuard(
        allowed_entities=frozenset({"maya.lin", "liam.ortiz"}),
        entity_fields=("owner",),
        numeric_fields=("amount",),
    )
    good = guard.verify(
        {"owner": "maya.lin", "amount": "420.50", "evidence": "Cloud Storage Fee 420.50 USD"},
        source_text=source_doc,
    )
    hallucinated = guard.verify(
        {"owner": "maya.lin", "amount": "9999.00", "evidence": "Cloud Storage Fee 420.50 USD"},
        source_text=source_doc,
    )

    gate = ContractGate(
        rules=(
            FieldRule("line_id", pattern=r"L-\d{2}"),
            FieldRule("amount", decimal_rule=DecimalRule(max_decimal_places=2, min_value=Decimal("0.01"), scale_factor=100)),
        ),
        unique_key=("line_id",),
    )
    batch = gate.validate_batch([
        {"line_id": "L-01", "amount": "420.50"},
        {"line_id": "L-02", "amount": "1500.00"},
    ])
    return {
        "grounded_extraction_ok": good.ok,
        "hallucinated_number_blocked": not hallucinated.ok,
        "batch_ok": batch.ok,
        "batch_total_cents": sum(r["amount"] for r in batch.accepted),
    }


if __name__ == "__main__":
    print(run_example())
