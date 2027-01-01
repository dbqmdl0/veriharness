"""Command-line interface for VeriHarness."""
from __future__ import annotations

import argparse
import json
from decimal import Decimal

from . import __version__
from .chaos import ChaosEvalSuite, format_markdown
from .contracts import ContractGate, DecimalRule, FieldRule
from .ledger import ApprovalLedger
from .mcp_adapter import MCPToolRegistry


def _run_demo() -> str:
    gate = ContractGate(
        rules=(
            FieldRule("account_id", pattern=r"ACC-\d{4}"),
            FieldRule("currency", choices=frozenset({"USD", "EUR"})),
            FieldRule("amount", decimal_rule=DecimalRule(max_decimal_places=2, min_value=Decimal("1.00"), max_value=Decimal("50000.00"), scale_factor=100)),
        )
    )
    ledger = ApprovalLedger(gate=gate)
    mcp = MCPToolRegistry()
    mcp.register(name="propose_wire", description="Propose vendor wire transfer", risk_tier="propose_only", gate=gate, ledger=ledger)

    resp = mcp.call_tool(
        "propose_wire",
        {"account_id": "ACC-2040", "currency": "USD", "amount": "1250.75"},
        actor="agent.treasury",
        resource_id="WIRE-2027-001",
        reason="Q1 cloud hosting invoice settlement",
    )
    pid = resp.data["proposal_id"]
    decided = ledger.decide(proposal_id=pid, approver="human.controller", approve=True, note="Invoice verified")
    state = ledger.lock("WIRE-2027-001", actor="human.controller")
    chain_ok, chain_msg = ledger.verify_audit_chain()
    return json.dumps(
        {
            "mcp_response": resp.code,
            "proposal_id": pid,
            "status": decided.status.value,
            "finalized_state_cents": dict(state),
            "audit_chain_verified": chain_ok,
            "audit_summary": chain_msg,
        },
        indent=2,
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="veriharness", description="VeriHarness — Fail-Closed Harness for Production AI Agents")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_bench = sub.add_parser("bench", help="Run the 20-case ChaosEvalSuite benchmark")
    p_bench.add_argument("--format", choices=("markdown", "json"), default="markdown")

    sub.add_parser("demo", help="Run an end-to-end MCP -> ContractGate -> ApprovalLedger demo")
    sub.add_parser("version", help="Print package version")

    p_mcp = sub.add_parser("mcp-serve", help="Run the zero-dependency MCP JSON-RPC 2.0 stdio server")
    p_mcp.add_argument("--db", default=None, help="Optional SQLite WAL database path for PersistentApprovalLedger")

    p_vdb = sub.add_parser("verify-db", help="Verify SHA-256 audit chain integrity of a SQLite PersistentApprovalLedger")
    p_vdb.add_argument("--db", required=True, help="Path to SQLite WAL ledger database")

    args = ap.parse_args(argv)
    if args.cmd == "version":
        print(f"veriharness {__version__}")
        return 0
    if args.cmd == "demo":
        print(_run_demo())
        return 0
    if args.cmd == "bench":
        report = ChaosEvalSuite().run_all()
        if args.format == "json":
            print(json.dumps(report, indent=2))
        else:
            print(format_markdown(report))
        return 0 if report["harness_blocked"] == report["total_cases"] else 1
    if args.cmd == "mcp-serve":
        from .mcp_server import build_default_mcp_server

        server, ledger = build_default_mcp_server(db_path=args.db)
        try:
            server.serve()
        finally:
            if hasattr(ledger, "close"):
                ledger.close()
        return 0
    if args.cmd == "verify-db":
        from .sqlite_ledger import PersistentApprovalLedger

        ledger = PersistentApprovalLedger(args.db)
        try:
            bundle = ledger.export_worm_bundle()
            print(json.dumps({k: v for k, v in bundle.items() if k != "events"}, indent=2))
            return 0 if bundle["chain_verified"] else 1
        finally:
            ledger.close()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
