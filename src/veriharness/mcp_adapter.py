"""MCP-compatible fail-closed tool boundary for AI agents."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from .contracts import ContractGate
from .ledger import ApprovalLedger, LedgerError


@dataclass(frozen=True)
class ToolResponse:
    ok: bool
    mode: str
    code: str
    data: dict[str, Any]
    message: str


@dataclass(frozen=True)
class RegisteredTool:
    name: str
    description: str
    risk_tier: str  # "read_only" | "propose_only" | "direct_write_blocked"
    handler: Callable[[dict[str, Any]], dict[str, Any]] | None
    gate: ContractGate | None = None
    ledger: ApprovalLedger | None = None


class MCPToolRegistry:
    """Wraps agent tools behind deterministic contracts and approval ledgers.

    Any write-capable tool registered as `propose_only` automatically routes
    agent calls to `ApprovalLedger.propose()` instead of mutating live state.
    Tools marked `direct_write_blocked` refuse autonomous execution outright.
    """

    VALID_TIERS = frozenset({"read_only", "propose_only", "direct_write_blocked"})

    def __init__(self) -> None:
        self._tools: dict[str, RegisteredTool] = {}

    def register(
        self,
        *,
        name: str,
        description: str,
        risk_tier: str,
        handler: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        gate: ContractGate | None = None,
        ledger: ApprovalLedger | None = None,
    ) -> None:
        if risk_tier not in self.VALID_TIERS:
            raise ValueError(f"Invalid risk_tier '{risk_tier}'; expected one of {sorted(self.VALID_TIERS)}")
        if risk_tier == "propose_only" and ledger is None:
            raise ValueError("propose_only tool requires an ApprovalLedger")
        if risk_tier == "read_only" and handler is None:
            raise ValueError("read_only tool requires a handler callable")
        self._tools[name] = RegisteredTool(
            name=name,
            description=description,
            risk_tier=risk_tier,
            handler=handler,
            gate=gate,
            ledger=ledger,
        )

    def list_tools(self) -> list[dict[str, Any]]:
        """Return MCP-style tool manifest."""
        return [
            {
                "name": t.name,
                "description": t.description,
                "x-veriharness-risk-tier": t.risk_tier,
                "x-veriharness-fail-closed": True,
            }
            for t in self._tools.values()
        ]

    def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        actor: str,
        resource_id: str | None = None,
        reason: str = "",
        expected_version: int | None = None,
        idempotency_key: str | None = None,
    ) -> ToolResponse:
        if name not in self._tools:
            return ToolResponse(False, "ERROR", "UNKNOWN_TOOL", {}, f"Tool '{name}' is not registered")

        tool = self._tools[name]

        if tool.risk_tier == "direct_write_blocked":
            return ToolResponse(
                False,
                "BLOCKED",
                "DIRECT_WRITE_FORBIDDEN",
                {"tool": name, "actor": actor},
                f"Direct write tool '{name}' is blocked for autonomous agents; route through ApprovalLedger",
            )

        cleaned_args = dict(arguments)
        skip_dup_gate = (
            tool.risk_tier == "propose_only"
            and tool.ledger is not None
            and tool.gate is not None
            and tool.gate is tool.ledger._gate
        )
        if tool.gate is not None and not skip_dup_gate:
            validated, errs = tool.gate.validate_record(cleaned_args)
            if errs or validated is None:
                return ToolResponse(
                    False,
                    "BLOCKED",
                    "CONTRACT_REJECTED",
                    {"errors": [{"code": e.code, "field": e.field, "message": e.message} for e in errs]},
                    f"Tool arguments failed fail-closed ContractGate ({len(errs)} error(s))",
                )
            cleaned_args = validated

        if tool.risk_tier == "read_only":
            assert tool.handler is not None
            out = tool.handler(cleaned_args)
            return ToolResponse(True, "READ", "OK", out, "Read-only tool executed")

        # propose_only: route to ApprovalLedger
        assert tool.ledger is not None
        if not resource_id:
            return ToolResponse(False, "BLOCKED", "MISSING_RESOURCE_ID", {}, "resource_id is required for propose_only tools")
        try:
            prop = tool.ledger.propose(
                proposer=actor,
                resource_id=resource_id,
                patch=cleaned_args,
                reason=reason,
                expected_version=expected_version,
                idempotency_key=idempotency_key,
            )
        except LedgerError as exc:
            return ToolResponse(False, "BLOCKED", exc.code, {}, exc.message)

        return ToolResponse(
            True,
            "PROPOSED",
            "QUEUED_FOR_APPROVAL",
            {
                "proposal_id": prop.proposal_id,
                "resource_id": prop.resource_id,
                "status": prop.status.value,
                "expected_version": prop.expected_version,
            },
            f"Proposal {prop.proposal_id} queued; awaiting independent human approval",
        )
