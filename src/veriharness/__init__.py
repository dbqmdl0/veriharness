"""VeriHarness: Deterministic-first verification harness for production AI agents."""
from __future__ import annotations

__version__ = "0.3.0"

from .chaos import ChaosEvalSuite
from .contracts import BatchResult, ContractGate, DecimalRule, FieldRule, ValidationError
from .decorators import GuardedTool, dispatch_tool_call, guarded_tool
from .guards import ExtractionGuard, GuardResult
from .ledger import ApprovalLedger, AuditEvent, LedgerError, Proposal, ProposalStatus
from .mcp_adapter import MCPToolRegistry, ToolResponse
from .mcp_server import MCPStdioServer, build_default_mcp_server
from .sqlite_ledger import PersistentApprovalLedger

__all__ = [
    "ApprovalLedger",
    "AuditEvent",
    "BatchResult",
    "ChaosEvalSuite",
    "ContractGate",
    "DecimalRule",
    "ExtractionGuard",
    "FieldRule",
    "GuardResult",
    "GuardedTool",
    "LedgerError",
    "MCPStdioServer",
    "MCPToolRegistry",
    "PersistentApprovalLedger",
    "Proposal",
    "ProposalStatus",
    "ToolResponse",
    "ValidationError",
    "__version__",
    "build_default_mcp_server",
    "dispatch_tool_call",
    "guarded_tool",
]
