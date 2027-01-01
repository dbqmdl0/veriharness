"""Unit tests for VeriHarness v0.2 @guarded_tool decorators and OpenAI/Anthropic/MCP adapters."""
from __future__ import annotations

import json
import unittest
from decimal import Decimal

from veriharness import (
    ApprovalLedger,
    ContractGate,
    DecimalRule,
    FieldRule,
    dispatch_tool_call,
    guarded_tool,
)


class TestDecoratorsAndAdapters(unittest.TestCase):
    def setUp(self) -> None:
        self.gate = ContractGate(
            rules=(
                FieldRule("account_id", required=True, choices=frozenset({"ACC-100", "ACC-200"})),
                FieldRule(
                    "amount",
                    required=True,
                    decimal_rule=DecimalRule(
                        max_decimal_places=2,
                        min_value=Decimal("0.01"),
                        max_value=Decimal("10000.00"),
                        scale_factor=100,
                    ),
                ),
            )
        )
        self.ledger = ApprovalLedger(gate=self.gate)

    def test_guarded_tool_propose_only_and_openai_anthropic_dispatch(self) -> None:
        @guarded_tool(
            risk_tier="propose_only",
            gate=self.gate,
            ledger=self.ledger,
            description="Propose a wire transfer patch",
            json_schema={
                "type": "object",
                "properties": {"account_id": {"type": "string"}, "amount": {"type": "string"}},
                "required": ["account_id", "amount"],
            },
        )
        def transfer_funds(args: dict) -> dict:  # pragma: no cover - must never execute directly
            raise AssertionError("propose_only handler must never mutate state directly")

        openai_schema = transfer_funds.to_openai_schema()
        anthropic_schema = transfer_funds.to_anthropic_schema()
        mcp_manifest = transfer_funds.to_mcp_manifest()
        self.assertEqual(openai_schema["type"], "function")
        self.assertEqual(openai_schema["function"]["name"], "transfer_funds")
        self.assertEqual(anthropic_schema["name"], "transfer_funds")
        self.assertTrue(mcp_manifest["x-veriharness-fail-closed"])

        tools = {"transfer_funds": transfer_funds}

        # OpenAI-style JSON string arguments -> queued for approval
        res_openai = dispatch_tool_call(
            tools,
            {"name": "transfer_funds", "arguments": json.dumps({"account_id": "ACC-100", "amount": "1250.50"})},
            actor="agent_alpha",
            resource_id="ACC-100",
            reason="Quarterly vendor payout",
        )
        self.assertTrue(res_openai.ok)
        self.assertEqual(res_openai.mode, "PROPOSED")
        self.assertEqual(res_openai.code, "QUEUED_FOR_APPROVAL")

        # Anthropic-style input dict with invalid amount -> fail-closed blocked
        res_bad = dispatch_tool_call(
            tools,
            {"name": "transfer_funds", "input": {"account_id": "ACC-100", "amount": "999999.00"}},
            actor="agent_alpha",
            resource_id="ACC-100",
            reason="Oversized wire test",
        )
        self.assertFalse(res_bad.ok)
        self.assertEqual(res_bad.mode, "BLOCKED")
        self.assertEqual(res_bad.code, "CONTRACT_FAILED")

    def test_direct_write_blocked_and_malformed_json_fail_closed(self) -> None:
        @guarded_tool(risk_tier="direct_write_blocked")
        def delete_production_db(args: dict) -> dict:  # pragma: no cover
            return {"deleted": True}

        @guarded_tool(risk_tier="read_only")
        def get_status(args: dict) -> dict:
            return {"status": "healthy", "echo": args.get("q")}

        tools = {"delete_production_db": delete_production_db, "get_status": get_status}

        blocked = dispatch_tool_call(tools, {"name": "delete_production_db", "input": {}}, actor="agent_rogue")
        self.assertFalse(blocked.ok)
        self.assertEqual(blocked.code, "DIRECT_WRITE_FORBIDDEN")

        malformed = dispatch_tool_call(tools, {"name": "get_status", "arguments": "{not-valid-json"}, actor="agent")
        self.assertFalse(malformed.ok)
        self.assertEqual(malformed.code, "MALFORMED_JSON")

        ok_read = dispatch_tool_call(tools, {"name": "get_status", "input": {"q": "ping"}}, actor="agent")
        self.assertTrue(ok_read.ok)
        self.assertEqual(ok_read.mode, "READ")
        self.assertEqual(ok_read.data["echo"], "ping")


if __name__ == "__main__":
    unittest.main()
