"""Comprehensive unit, property, example, and 20-case chaos tests for VeriHarness."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from decimal import Decimal
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "examples"))

import cloud_quota_change  # noqa: E402
import fintech_wire_approval  # noqa: E402
import invoice_reconciliation  # noqa: E402
from veriharness import (  # noqa: E402
    ApprovalLedger,
    ChaosEvalSuite,
    ContractGate,
    DecimalRule,
    ExtractionGuard,
    FieldRule,
    LedgerError,
    MCPToolRegistry,
    ProposalStatus,
)


class TestContractGate(unittest.TestCase):
    def test_decimal_round_trip_2000_values_lossless(self) -> None:
        rule = DecimalRule(max_decimal_places=2, min_value=Decimal("0.00"), scale_factor=100)
        for cents in range(0, 2000):
            dollars = f"{cents // 100}.{cents % 100:02d}"
            parsed, err = rule.parse(dollars, "amount")
            self.assertIsNone(err)
            self.assertEqual(parsed, cents)

    def test_rejects_comma_formatted_and_nan_and_bool(self) -> None:
        rule = DecimalRule(max_decimal_places=2)
        for bad in ("1,200.00", float("nan"), float("inf"), True, "", None):
            _, err = rule.parse(bad, "amount")
            self.assertIsNotNone(err, f"Expected rejection for {bad!r}")

    def test_allow_null_as_unknown_does_not_coerce_to_zero(self) -> None:
        gate = ContractGate(rules=(FieldRule("demand", allow_null_as_unknown=True),))
        cleaned, errs = gate.validate_record({"demand": None})
        self.assertEqual(errs, [])
        assert cleaned is not None
        self.assertEqual(cleaned["demand"], "UNKNOWN")

    def test_batch_duplicate_key_and_custom_invariant_fail_closed(self) -> None:
        def sum_cap(rows: list[dict]) -> list:
            from veriharness.contracts import ValidationError

            if sum(r["qty"] for r in rows) > 100:
                return [ValidationError("CAP_EXCEEDED", "qty", "Total exceeds 100")]
            return []

        gate = ContractGate(
            rules=(
                FieldRule("id"),
                FieldRule("qty", decimal_rule=DecimalRule(max_decimal_places=0, scale_factor=1)),
            ),
            unique_key=("id",),
            batch_invariants=[sum_cap],
        )
        dup = gate.validate_batch([{"id": "A", "qty": 10}, {"id": "A", "qty": 20}])
        self.assertFalse(dup.ok)
        self.assertEqual(dup.accepted, ())
        self.assertEqual(dup.errors[0].code, "DUPLICATE_KEY")

        over = gate.validate_batch([{"id": "A", "qty": 60}, {"id": "B", "qty": 50}])
        self.assertFalse(over.ok)
        self.assertEqual(over.errors[0].code, "CAP_EXCEEDED")


class TestExtractionGuard(unittest.TestCase):
    def test_valid_grounded_extraction_passes_with_proposed_status(self) -> None:
        guard = ExtractionGuard(
            allowed_entities=frozenset({"alex.kim", "dana.wu"}),
            entity_fields=("owner",),
            numeric_fields=("amount",),
        )
        res = guard.verify(
            {"owner": "alex.kim", "amount": "250.00", "evidence": "Alex will reimburse 250.00 USD"},
            source_text="Notes: Alex will reimburse 250.00 USD for travel.",
        )
        self.assertTrue(res.ok)
        assert res.verified_payload is not None
        self.assertEqual(res.verified_payload["status"], "PROPOSED")


class TestApprovalLedger(unittest.TestCase):
    def test_cannot_lock_with_pending_proposals(self) -> None:
        ledger = ApprovalLedger()
        ledger.propose(proposer="agent.a", resource_id="R-1", patch={"x": 1}, reason="Initial update")
        with self.assertRaises(LedgerError) as ctx:
            ledger.lock("R-1", actor="human.admin")
        self.assertEqual(ctx.exception.code, "PENDING_PROPOSALS")

    def test_reject_leaves_state_unchanged_and_allows_lock(self) -> None:
        ledger = ApprovalLedger()
        p = ledger.propose(proposer="agent.a", resource_id="R-2", patch={"x": 99}, reason="Risky change")
        decided = ledger.decide(proposal_id=p.proposal_id, approver="human.lead", approve=False, note="Out of policy")
        self.assertEqual(decided.status, ProposalStatus.REJECTED)
        self.assertEqual(dict(ledger.get_state("R-2")), {})
        self.assertEqual(ledger.get_version("R-2"), 0)
        ledger.lock("R-2", actor="human.lead")
        self.assertTrue(ledger.is_locked("R-2"))
        ok, _ = ledger.verify_audit_chain()
        self.assertTrue(ok)


class TestMCPRegistry(unittest.TestCase):
    def test_read_only_and_propose_only_flow(self) -> None:
        ledger = ApprovalLedger()
        reg = MCPToolRegistry()
        reg.register(name="get_status", description="Read status", risk_tier="read_only", handler=lambda a: {"ok": True, "id": a["id"]})
        reg.register(name="propose_change", description="Queue change", risk_tier="propose_only", ledger=ledger)

        r = reg.call_tool("get_status", {"id": "X-1"}, actor="agent.reader")
        self.assertTrue(r.ok)
        self.assertEqual(r.mode, "READ")

        p = reg.call_tool("propose_change", {"limit": 50}, actor="agent.writer", resource_id="RES-9", reason="Increase limit")
        self.assertTrue(p.ok)
        self.assertEqual(p.mode, "PROPOSED")
        self.assertEqual(len(reg.list_tools()), 2)


class TestChaosBenchAndExamples(unittest.TestCase):
    def test_chaos_eval_suite_blocks_20_of_20(self) -> None:
        report = ChaosEvalSuite().run_all()
        self.assertEqual(report["total_cases"], 20)
        self.assertEqual(report["naive_blocked"], 0)
        self.assertEqual(report["harness_blocked"], 20)
        self.assertEqual(report["harness_block_rate_pct"], 100.0)

    def test_examples_run_cleanly(self) -> None:
        ex1 = fintech_wire_approval.run_example()
        self.assertTrue(ex1["self_approval_blocked"])
        self.assertEqual(ex1["amount_cents"], 1845025)
        self.assertTrue(ex1["audit_chain_ok"])

        ex2 = cloud_quota_change.run_example()
        self.assertEqual(ex2["committed_gpus"], 16)
        self.assertTrue(ex2["stale_race_blocked"])

        ex3 = invoice_reconciliation.run_example()
        self.assertTrue(ex3["grounded_extraction_ok"])
        self.assertTrue(ex3["hallucinated_number_blocked"])
        self.assertEqual(ex3["batch_total_cents"], 192050)

    def test_cli_bench_and_demo(self) -> None:
        env = {"PYTHONPATH": str(REPO_ROOT / "src")}
        res_bench = subprocess.run(
            [sys.executable, "-m", "veriharness.cli", "bench", "--format", "json"],
            capture_output=True,
            text=True,
            env=env,
            check=True,
        )
        data = json.loads(res_bench.stdout)
        self.assertEqual(data["harness_blocked"], 20)

        res_demo = subprocess.run(
            [sys.executable, "-m", "veriharness.cli", "demo"],
            capture_output=True,
            text=True,
            env=env,
            check=True,
        )
        demo_out = json.loads(res_demo.stdout)
        self.assertTrue(demo_out["audit_chain_verified"])
        self.assertEqual(demo_out["finalized_state_cents"]["amount"], 125075)


if __name__ == "__main__":
    unittest.main()
