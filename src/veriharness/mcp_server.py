"""Zero-dependency Model Context Protocol (MCP) JSON-RPC 2.0 stdio server for VeriHarness."""
from __future__ import annotations

import json
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any, TextIO

from . import __version__
from .contracts import ContractGate, DecimalRule, FieldRule
from .ledger import ApprovalLedger
from .mcp_adapter import MCPToolRegistry
from .sqlite_ledger import PersistentApprovalLedger

MCP_PROTOCOL_VERSION = "2024-11-05"


class MCPStdioServer:
    """Standards-compliant JSON-RPC 2.0 stdio server exposing an MCPToolRegistry."""

    def __init__(self, registry: MCPToolRegistry, *, server_name: str = "veriharness-mcp") -> None:
        self._registry = registry
        self._server_name = server_name

    def handle_message(self, raw_line: str) -> dict[str, Any] | None:
        """Process one JSON-RPC 2.0 line and return a response dict (or None for notifications)."""
        try:
            msg = json.loads(raw_line)
        except json.JSONDecodeError as exc:
            return {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }

        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "method" not in msg:
            return {
                "jsonrpc": "2.0",
                "id": msg.get("id") if isinstance(msg, dict) else None,
                "error": {"code": -32600, "message": "Invalid JSON-RPC 2.0 request"},
            }

        req_id = msg.get("id")
        method = msg["method"]
        params = msg.get("params") or {}

        # Notifications have no id and expect no reply
        if method == "notifications/initialized" and req_id is None:
            return None

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": self._server_name, "version": __version__},
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}

        if method == "tools/list":
            tools = []
            for entry in self._registry.list_tools():
                tools.append(
                    {
                        "name": entry["name"],
                        "description": f"[{entry['x-veriharness-risk-tier']}] {entry['description']}",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "actor": {"type": "string", "description": "Agent actor identity"},
                                "resource_id": {"type": "string", "description": "Target ledger resource ID"},
                                "reason": {"type": "string", "description": "Audit reason (>= 5 chars)"},
                                "arguments": {"type": "object", "description": "Tool payload validated by ContractGate"},
                            },
                            "additionalProperties": True,
                        },
                    }
                )
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": tools}}

        if method == "tools/call":
            if not isinstance(params, dict) or not isinstance(params.get("name"), str):
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": "Invalid params: 'name' is required"},
                }
            tool_name = params["name"]
            raw_args = params.get("arguments") or {}
            if not isinstance(raw_args, dict):
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": "Invalid params: 'arguments' must be an object"},
                }

            actor = str(raw_args.get("actor", "mcp.agent"))
            resource_id = raw_args.get("resource_id")
            reason = str(raw_args.get("reason", ""))
            expected_version = raw_args.get("expected_version")
            idempotency_key = raw_args.get("idempotency_key")
            payload = raw_args.get("arguments") if isinstance(raw_args.get("arguments"), dict) else raw_args

            resp = self._registry.call_tool(
                tool_name,
                payload,
                actor=actor,
                resource_id=str(resource_id) if resource_id is not None else None,
                reason=reason,
                expected_version=int(expected_version) if expected_version is not None else None,
                idempotency_key=str(idempotency_key) if idempotency_key is not None else None,
            )
            result_body = {
                "ok": resp.ok,
                "mode": resp.mode,
                "code": resp.code,
                "data": resp.data,
                "message": resp.message,
            }
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(result_body, sort_keys=True)}],
                    "isError": not resp.ok,
                },
            }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    def serve(self, stdin: TextIO | None = None, stdout: TextIO | None = None) -> None:
        """Read newline-delimited JSON-RPC 2.0 requests from stdin and write responses to stdout."""
        in_stream = stdin or sys.stdin
        out_stream = stdout or sys.stdout
        for line in in_stream:
            stripped = line.strip()
            if not stripped:
                continue
            reply = self.handle_message(stripped)
            if reply is not None:
                out_stream.write(json.dumps(reply, separators=(",", ":")) + "\n")
                out_stream.flush()


def build_default_mcp_server(db_path: str | Path | None = None) -> tuple[MCPStdioServer, ApprovalLedger]:
    """Construct a ready-to-run fail-closed MCP server backed by SQLite WAL or in-memory ledger."""
    gate = ContractGate(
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
    ledger: ApprovalLedger = PersistentApprovalLedger(db_path, gate=gate) if db_path else ApprovalLedger(gate=gate)
    registry = MCPToolRegistry()
    registry.register(
        name="get_resource_state",
        description="Read-only lookup of a governed ledger resource state and version",
        risk_tier="read_only",
        handler=lambda args: {
            "resource_id": str(args.get("resource_id", "")),
            "version": ledger.get_version(str(args.get("resource_id", ""))),
            "locked": ledger.is_locked(str(args.get("resource_id", ""))),
            "state": dict(ledger.get_state(str(args.get("resource_id", "")))),
        },
    )
    registry.register(
        name="propose_wire",
        description="Queue a wire transfer proposal into the immutable ApprovalLedger (never mutates directly)",
        risk_tier="propose_only",
        gate=gate,
        ledger=ledger,
    )
    registry.register(
        name="delete_ledger_direct",
        description="Blocked destructive write tool demonstrating fail-closed direct_write_blocked defense",
        risk_tier="direct_write_blocked",
    )
    return MCPStdioServer(registry), ledger
