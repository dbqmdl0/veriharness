"""Drop-in decorators and OpenAI/Anthropic/MCP tool-call adapters for VeriHarness."""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable

from .contracts import ContractGate
from .ledger import ApprovalLedger, LedgerError
from .mcp_adapter import MCPToolRegistry, ToolResponse


@dataclass
class GuardedTool:
    """Callable wrapper enforcing fail-closed contracts and approval-ledger boundaries."""

    name: str
    description: str
    risk_tier: str
    fn: Callable[[dict[str, Any]], dict[str, Any]]
    gate: ContractGate | None = None
    ledger: ApprovalLedger | None = None
    json_schema: dict[str, Any] | None = None

    def __call__(
        self,
        arguments: dict[str, Any],
        *,
        actor: str = "agent",
        resource_id: str | None = None,
        reason: str = "",
        expected_version: int | None = None,
        idempotency_key: str | None = None,
    ) -> ToolResponse:
        if self.risk_tier == "direct_write_blocked":
            return ToolResponse(
                False,
                "BLOCKED",
                "DIRECT_WRITE_FORBIDDEN",
                {"tool": self.name, "actor": actor},
                f"Direct write tool '{self.name}' is blocked for autonomous agents; route through ApprovalLedger",
            )

        if not isinstance(arguments, dict):
            return ToolResponse(
                False,
                "BLOCKED",
                "INVALID_ARGUMENTS",
                {},
                "Tool arguments must be a JSON object/dict",
            )

        cleaned_args = dict(arguments)
        skip_dup_gate = (
            self.risk_tier == "propose_only"
            and self.ledger is not None
            and self.gate is not None
            and self.gate is self.ledger._gate
        )
        if self.gate is not None and not skip_dup_gate:
            validated, errs = self.gate.validate_record(cleaned_args)
            if errs or validated is None:
                return ToolResponse(
                    False,
                    "BLOCKED",
                    "CONTRACT_REJECTED",
                    {"errors": [{"code": e.code, "field": e.field, "message": e.message} for e in errs]},
                    f"Tool arguments failed fail-closed ContractGate ({len(errs)} error(s))",
                )
            cleaned_args = validated

        if self.risk_tier == "read_only":
            out = self.fn(cleaned_args)
            return ToolResponse(True, "READ", "OK", out, "Read-only guarded tool executed")

        # propose_only
        if self.ledger is None:
            return ToolResponse(False, "BLOCKED", "MISSING_LEDGER", {}, "propose_only tool requires an ApprovalLedger")
        if not resource_id:
            return ToolResponse(False, "BLOCKED", "MISSING_RESOURCE_ID", {}, "resource_id is required for propose_only tools")
        try:
            prop = self.ledger.propose(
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

    def _parameters_schema(self) -> dict[str, Any]:
        if self.json_schema is not None:
            return dict(self.json_schema)
        return {"type": "object", "properties": {}, "additionalProperties": True}

    def to_openai_schema(self) -> dict[str, Any]:
        """Export OpenAI Function/Tool Calling schema."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": f"[{self.risk_tier}] {self.description}",
                "parameters": self._parameters_schema(),
            },
        }

    def to_anthropic_schema(self) -> dict[str, Any]:
        """Export Anthropic Tool Use schema."""
        return {
            "name": self.name,
            "description": f"[{self.risk_tier}] {self.description}",
            "input_schema": self._parameters_schema(),
        }

    def to_mcp_manifest(self) -> dict[str, Any]:
        """Export MCP tool manifest entry."""
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self._parameters_schema(),
            "x-veriharness-risk-tier": self.risk_tier,
            "x-veriharness-fail-closed": True,
        }


def guarded_tool(
    *,
    risk_tier: str,
    gate: ContractGate | None = None,
    ledger: ApprovalLedger | None = None,
    name: str | None = None,
    description: str | None = None,
    json_schema: dict[str, Any] | None = None,
) -> Callable[[Callable[[dict[str, Any]], dict[str, Any]]], GuardedTool]:
    """Decorator turning any Python handler into a fail-closed GuardedTool."""
    if risk_tier not in MCPToolRegistry.VALID_TIERS:
        raise ValueError(f"Invalid risk_tier '{risk_tier}'; expected one of {sorted(MCPToolRegistry.VALID_TIERS)}")
    if risk_tier == "propose_only" and ledger is None:
        raise ValueError("propose_only guarded_tool requires an ApprovalLedger")

    def decorator(fn: Callable[[dict[str, Any]], dict[str, Any]]) -> GuardedTool:
        tool_name = name or fn.__name__
        tool_desc = description or (fn.__doc__ or "").strip() or f"Guarded tool {tool_name}"
        return GuardedTool(
            name=tool_name,
            description=tool_desc,
            risk_tier=risk_tier,
            fn=fn,
            gate=gate,
            ledger=ledger,
            json_schema=json_schema,
        )

    return decorator


def dispatch_tool_call(
    tools: dict[str, GuardedTool],
    payload: dict[str, Any],
    *,
    actor: str = "agent",
    resource_id: str | None = None,
    reason: str = "",
    expected_version: int | None = None,
    idempotency_key: str | None = None,
) -> ToolResponse:
    """Dispatch an OpenAI (`arguments` JSON string/dict) or Anthropic (`input` dict) tool call safely."""
    name = payload.get("name") or (payload.get("function") or {}).get("name")
    if not isinstance(name, str) or name not in tools:
        return ToolResponse(False, "ERROR", "UNKNOWN_TOOL", {"name": name}, f"Tool '{name}' is not registered")

    raw_args: Any
    if "input" in payload:
        raw_args = payload["input"]
    elif "arguments" in payload:
        raw_args = payload["arguments"]
    elif isinstance(payload.get("function"), dict) and "arguments" in payload["function"]:
        raw_args = payload["function"]["arguments"]
    else:
        raw_args = {}

    if isinstance(raw_args, str):
        try:
            raw_args = json.loads(raw_args)
        except json.JSONDecodeError as exc:
            return ToolResponse(False, "BLOCKED", "MALFORMED_JSON", {}, f"Invalid JSON arguments: {exc}")

    if not isinstance(raw_args, dict):
        return ToolResponse(False, "BLOCKED", "INVALID_ARGUMENTS", {}, "Parsed tool arguments must be a JSON object")

    return tools[name](
        raw_args,
        actor=actor,
        resource_id=resource_id,
        reason=reason,
        expected_version=expected_version,
        idempotency_key=idempotency_key,
    )
