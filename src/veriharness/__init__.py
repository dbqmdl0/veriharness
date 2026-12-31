"""VeriHarness: Deterministic-first verification harness for production AI agents."""
from __future__ import annotations

from .chaos import ChaosEvalSuite
from .contracts import BatchResult, ContractGate, DecimalRule, FieldRule, ValidationError
from .guards import ExtractionGuard, GuardResult
from .ledger import ApprovalLedger, AuditEvent, LedgerError, Proposal, ProposalStatus
from .mcp_adapter import MCPToolRegistry, ToolResponse

__version__ = "0.1.0"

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
    "LedgerError",
    "MCPToolRegistry",
    "Proposal",
    "ProposalStatus",
    "ToolResponse",
    "ValidationError",
    "__version__",
]
