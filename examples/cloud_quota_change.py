"""Clean-Room Example 2: Cloud Infrastructure GPU Quota Change Ledger."""
from __future__ import annotations

from decimal import Decimal

from veriharness import ApprovalLedger, ContractGate, DecimalRule, FieldRule, LedgerError


def run_example() -> dict:
    gate = ContractGate(
        rules=(
            FieldRule("cluster_id", pattern=r"prod-[a-z]+-\d{2}"),
            FieldRule("gpu_count", decimal_rule=DecimalRule(max_decimal_places=0, min_value=Decimal("1"), max_value=Decimal("128"), scale_factor=1)),
            FieldRule("budget_cap_usd", decimal_rule=DecimalRule(max_decimal_places=2, min_value=Decimal("100.00"), max_value=Decimal("50000.00"), scale_factor=100)),
        )
    )
    ledger = ApprovalLedger(gate=gate)
    p1 = ledger.propose(
        proposer="agent.capacity_bot",
        resource_id="prod-us-01",
        patch={"cluster_id": "prod-us-01", "gpu_count": 16, "budget_cap_usd": "12000.00"},
        reason="Anticipated traffic burst for inference cluster",
        idempotency_key="quota-req-1",
    )
    p2 = ledger.propose(
        proposer="agent.other_bot",
        resource_id="prod-us-01",
        patch={"cluster_id": "prod-us-01", "gpu_count": 64, "budget_cap_usd": "48000.00"},
        reason="Competing scale-up request on same baseline version",
        idempotency_key="quota-req-2",
    )
    ledger.decide(proposal_id=p1.proposal_id, approver="sre.lead@cloudops.example", approve=True)

    # Second concurrent proposal fails freshness check
    stale_blocked = False
    try:
        ledger.decide(proposal_id=p2.proposal_id, approver="sre.lead@cloudops.example", approve=True)
    except LedgerError as exc:
        stale_blocked = exc.code == "STALE_PROPOSAL"

    return {
        "committed_gpus": ledger.get_state("prod-us-01")["gpu_count"],
        "version": ledger.get_version("prod-us-01"),
        "stale_race_blocked": stale_blocked,
    }


if __name__ == "__main__":
    print(run_example())
