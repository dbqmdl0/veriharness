"""Unit & protocol tests for VeriHarness v0.3 PersistentApprovalLedger and MCP stdio server."""
from __future__ import annotations

import io
import json
import sqlite3
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from veriharness import (
    ContractGate,
    DecimalRule,
    FieldRule,
    LedgerError,
    PersistentApprovalLedger,
    build_default_mcp_server,
)
from veriharness.cli import main as cli_main


class TestPersistentLedgerAndMCPServer(unittest.TestCase):
    def _gate(self) -> ContractGate:
        return ContractGate(
            rules=(
                FieldRule("account_id", pattern=r"ACC-\d{4}"),
                FieldRule("currency", choices=frozenset({"USD", "EUR"})),
                FieldRule(
                    "amount",
                    decimal_rule=DecimalRule(
                        max_decimal_places=2,
                        min_value=Decimal("1.00"),
                        max_value=Decimal("50000.00"),
                        scale_factor=100,
                    ),
                ),
            )
        )

    def test_sqlite_wal_persistence_across_restart_and_tamper_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "ledger.db"

            # Session 1: propose, block self-approval, human approve, lock
            l1 = PersistentApprovalLedger(db_path, gate=self._gate())
            prop = l1.propose(
                proposer="agent.treasury",
                resource_id="WIRE-9001",
                patch={"account_id": "ACC-2040", "currency": "USD", "amount": "1250.75"},
                reason="Quarterly cloud invoice",
            )
            with self.assertRaises(LedgerError) as ctx:
                l1.decide(proposal_id=prop.proposal_id, approver="agent.treasury", approve=True)
            self.assertEqual(ctx.exception.code, "SELF_APPROVAL_FORBIDDEN")

            l1.decide(proposal_id=prop.proposal_id, approver="human.controller", approve=True, note="Verified")
            l1.lock("WIRE-9001", actor="human.controller")
            l1.close()

            # Session 2: reopen fresh instance and verify full hydration & WORM bundle
            l2 = PersistentApprovalLedger(db_path, gate=self._gate())
            self.assertTrue(l2.is_locked("WIRE-9001"))
            self.assertEqual(l2.get_version("WIRE-9001"), 1)
            self.assertEqual(l2.get_state("WIRE-9001")["amount"], 125075)
            bundle = l2.export_worm_bundle()
            self.assertTrue(bundle["chain_verified"])
            self.assertEqual(bundle["event_count"], 4)
            self.assertEqual(len(bundle["root_sha256"]), 64)
            l2.close()

            # CLI verify-db passes before tampering
            self.assertEqual(cli_main(["verify-db", "--db", str(db_path)]), 0)

            # Out-of-band SQL tampering -> verify_audit_chain & CLI verify-db MUST fail closed
            conn = sqlite3.connect(str(db_path))
            conn.execute("UPDATE audit_events SET actor = 'tampered.attacker' WHERE seq = 1")
            conn.commit()
            conn.close()

            l3 = PersistentApprovalLedger(db_path, gate=self._gate())
            ok, msg = l3.verify_audit_chain()
            self.assertFalse(ok)
            self.assertIn("Tampered", msg)
            l3.close()
            self.assertEqual(cli_main(["verify-db", "--db", str(db_path)]), 1)

    def test_mcp_stdio_jsonrpc_lifecycle_and_fail_closed_boundaries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "mcp.db"
            server, ledger = build_default_mcp_server(db_path=db_path)
            try:
                requests = [
                    json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
                    json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                    json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
                    json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": 3,
                            "method": "tools/call",
                            "params": {
                                "name": "propose_wire",
                                "arguments": {
                                    "actor": "agent.mcp",
                                    "resource_id": "WIRE-MCP-1",
                                    "reason": "MCP server test wire",
                                    "arguments": {"account_id": "ACC-1024", "currency": "USD", "amount": "500.00"},
                                },
                            },
                        }
                    ),
                    json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": 4,
                            "method": "tools/call",
                            "params": {"name": "delete_ledger_direct", "arguments": {"actor": "agent.mcp"}},
                        }
                    ),
                    "{malformed-json-line",
                ]
                stdin = io.StringIO("\n".join(requests) + "\n")
                stdout = io.StringIO()
                server.serve(stdin=stdin, stdout=stdout)

                replies = [json.loads(line) for line in stdout.getvalue().strip().splitlines()]
                # 5 replies (notification produces no reply)
                self.assertEqual(len(replies), 5)
                self.assertEqual(replies[0]["result"]["serverInfo"]["name"], "veriharness-mcp")
                tool_names = [t["name"] for t in replies[1]["result"]["tools"]]
                self.assertIn("propose_wire", tool_names)
                self.assertIn("delete_ledger_direct", tool_names)

                propose_payload = json.loads(replies[2]["result"]["content"][0]["text"])
                self.assertFalse(replies[2]["result"]["isError"])
                self.assertEqual(propose_payload["code"], "QUEUED_FOR_APPROVAL")

                blocked_payload = json.loads(replies[3]["result"]["content"][0]["text"])
                self.assertTrue(replies[3]["result"]["isError"])
                self.assertEqual(blocked_payload["code"], "DIRECT_WRITE_FORBIDDEN")

                self.assertEqual(replies[4]["error"]["code"], -32700)
            finally:
                if hasattr(ledger, "close"):
                    ledger.close()


if __name__ == "__main__":
    unittest.main()
