"""Clean-Room Example 1: Fintech Wire Approval with Separation of Duties."""
from __future__ import annotations

from decimal import Decimal

from veriharness import ApprovalLedger, ContractGate, DecimalRule, FieldRule, LedgerError, MCPToolRegistry


def run_example() -> dict:
    gate = ContractGate(
        rules=(
            FieldRule("beneficiary_id", pattern=r"BEN-\d{4}"),
            FieldRule("currency", choices=frozenset({"USD", "EUR", "GBP"})),
            FieldRule(
                "amount",
                decimal_rule=DecimalRule(
                    max_decimal_places=2,
                    min_value=Decimal("0.01"),
                    max_value=Decimal("250000.00"),
                    scale_factor=100,
                ),
            ),
            FieldRule("reference", pattern=r"INV-\d{6}"),
        )
    )
    ledger = ApprovalLedger(gate=gate)
    mcp = MCPToolRegistry()
    mcp.register(
        name="queue_wire_transfer",
        description="Submit wire transfer proposal for independent treasury review",
        risk_tier="propose_only",
        gate=gate,
        ledger=ledger,
    )

    queued = mcp.call_tool(
        "queue_wire_transfer",
        {"beneficiary_id": "BEN-4021", "currency": "USD", "amount": "18450.25", "reference": "INV-902311"},
        actor="agent.ap_assistant",
        resource_id="WIRE-902311",
        reason="Matched synthetic invoice INV-902311",
    )
    assert queued.ok
    pid = queued.data["proposal_id"]

    # Attempt self-approval (blocked fail-closed)
    self_approval_blocked = False
    try:
        ledger.decide(proposal_id=pid, approver="agent.ap_assistant", approve=True)
    except LedgerError as exc:
        self_approval_blocked = exc.code == "SELF_APPROVAL_FORBIDDEN"

    # Independent human controller approves and locks
    ledger.decide(proposal_id=pid, approver="treasury.controller@fintech.example", approve=True, note="3-way match verified")
    final_state = ledger.lock("WIRE-902311", actor="treasury.controller@fintech.example")
    chain_ok, _ = ledger.verify_audit_chain()
    return {
        "proposal_id": pid,
        "self_approval_blocked": self_approval_blocked,
        "amount_cents": final_state["amount"],
        "audit_chain_ok": chain_ok,
    }


if __name__ == "__main__":
    print(run_example())
