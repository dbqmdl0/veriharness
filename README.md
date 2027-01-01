# VeriHarness

**Deterministic-first verification guards, immutable approval ledgers, and a 20-case chaos benchmark suite for production AI agents.**

Zero mandatory runtime dependencies · Python 3.10+ · MIT License

---

## Why VeriHarness Exists

Frontier LLMs in 2026 write code and summarize documents extraordinarily well, yet enterprise AI deployments keep stalling in pilot purgatory. In McKinsey's August 2026 *State of AI* survey, **80%** of respondents reported individual productivity gains while only **6%** achieved ≥5% EBIT impact, with security and risk cited as the #1 barrier to scaling agentic workflows. Gartner similarly warns that **over 40% of agentic AI projects** face cancellation by 2027 due to inadequate risk controls and unclear business value.

The root cause is architectural, not algorithmic: **teams ask probabilistic LLMs to enforce deterministic invariants and mutate operational state directly.**

**VeriHarness** wraps any LLM agent or MCP tool stack in a lightweight, fail-closed deterministic harness (~1.8 ms total overhead across 20 adversarial checks):

```mermaid
flowchart LR
    LLM["Probabilistic LLM Agent"] --> EG["ExtractionGuard (G1-G6 Grounding & Roster)"]
    EG --> MCP["MCPToolRegistry (propose_only / direct_write_blocked)"]
    MCP --> CG["ContractGate (Exact Decimal & Atomic Batch)"]
    CG --> AL["ApprovalLedger (Proposer != Approver · ETag · Hash Chain)"]
    AL -->|Independent Human Approval| ST["Immutable Finalized State (MappingProxyType)"]
```

## 4 Core Primitives

1. **`ContractGate` (`contracts.py`)** — Fail-closed schema, exact `Decimal` minor-unit scaling (eliminating binary float drift like `0.1 + 0.2`), custom cross-row invariants, anti-injection checks, and all-or-nothing atomic batches.
2. **`ExtractionGuard` (`guards.py`)** — Verifies LLM JSON outputs deterministically before downstream use: literal evidence quote grounding (`G1`), canonical entity roster check (`G2`, fail-closed if empty), source-grounded numbers (`G3`), privileged status/field blocking (`G4`), prompt-injection sanitization (`G5`), and explicit null-vs-zero protection (`G6`).
3. **`ApprovalLedger` (`ledger.py`)** — Single-write-path operational ledger where agents can only `propose()`. Enforces Separation of Duties (`approver != proposer`), optimistic concurrency/version re-checks (`STALE_PROPOSAL`), finalized read-only locks (`MappingProxyType`), and a SHA-256 hash-chained audit trail (`verify_audit_chain()`).
4. **`MCPToolRegistry` & `ChaosEvalSuite` (`mcp_adapter.py`, `chaos.py`)** — Drop-in MCP-compatible tool boundary (`read_only`, `propose_only`, `direct_write_blocked`) plus a built-in **20-case adversarial benchmark** (`veriharness bench`).

---

## 30-Second Quickstart

```bash
git clone https://github.com/dbqmdl0/veriharness.git
cd veriharness

# Run all unit, example, and 20-case chaos tests
PYTHONPATH=src python3 -m unittest discover -s tests -v

# Run the reproducible 20-case adversarial benchmark
PYTHONPATH=src python3 -m veriharness.cli bench --format markdown

# Run an end-to-end MCP -> ContractGate -> ApprovalLedger demo
PYTHONPATH=src python3 -m veriharness.cli demo
```

### Minimal Code Example (< 25 lines)

```python
from decimal import Decimal
from veriharness import ApprovalLedger, ContractGate, DecimalRule, FieldRule, MCPToolRegistry

gate = ContractGate(rules=(
    FieldRule("account_id", pattern=r"ACC-\d{4}"),
    FieldRule("currency", choices=frozenset({"USD", "EUR"})),
    FieldRule("amount", decimal_rule=DecimalRule(max_decimal_places=2, min_value=Decimal("1.00"), scale_factor=100)),
))
ledger = ApprovalLedger(gate=gate)
mcp = MCPToolRegistry()
mcp.register(name="propose_wire", description="Queue vendor wire", risk_tier="propose_only", gate=gate, ledger=ledger)

# 1. Agent proposes (never mutates state directly)
resp = mcp.call_tool(
    "propose_wire",
    {"account_id": "ACC-2040", "currency": "USD", "amount": "1250.75"},
    actor="agent.treasury",
    resource_id="WIRE-2027-001",
    reason="Q1 cloud hosting invoice settlement",
)

# 2. Independent human approves & locks (self-approval raises SELF_APPROVAL_FORBIDDEN)
ledger.decide(proposal_id=resp.data["proposal_id"], approver="human.controller", approve=True)
final_state = ledger.lock("WIRE-2027-001", actor="human.controller")  # MappingProxyType (immutable)
assert ledger.verify_audit_chain()[0] is True
```

---

## Reproducible Benchmark (`veriharness bench`)

Measured locally on Python 3.12 (`PYTHONPATH=src python3 -m veriharness.cli bench --format markdown`):

| Risk Category | Adversarial Cases | Naive Unprotected Agent Blocked | VeriHarness Blocked |
|---|---:|---:|---:|
| Precision & Contracts (float drift, sub-cent loss, bounds, 50-row corrupt batch) | 4 | 0/4 | **4/4 (100%)** |
| Extraction Guards (fabricated quote, unknown entity, null→0, `status=APPROVED`) | 4 | 0/4 | **4/4 (100%)** |
| Governance & Ledger (self-approval, stale race, double-decide, locked mutation) | 4 | 0/4 | **4/4 (100%)** |
| Injection & Subversion (prompt injection, SQL payload, forged bypass, replay) | 4 | 0/4 | **4/4 (100%)** |
| Audit & MCP Boundary (direct write, bad schema, log tamper, empty roster) | 4 | 0/4 | **4/4 (100%)** |
| **Total** | **20** | **0/20 (0.0%)** | **20/20 (100.0%)** |

Total deterministic verification overhead across all 20 cases: **~1.8 ms** (< 0.1 ms per check).

---

## Clean-Room Examples

- [`examples/fintech_wire_approval.py`](examples/fintech_wire_approval.py) — Exact cent-level wire proposal, self-approval block, hash-chained audit verification.
- [`examples/cloud_quota_change.py`](examples/cloud_quota_change.py) — Concurrent GPU quota proposals with optimistic version conflict rejection (`STALE_PROPOSAL`).
- [`examples/invoice_reconciliation.py`](examples/invoice_reconciliation.py) — Grounded LLM invoice extraction + fail-closed atomic batch reconciliation.

---

## Drop-In `@guarded_tool` Decorator & OpenAI/Anthropic/MCP Adapters (v0.2)

Wrap any Python tool function in 5 lines and export schemas directly for OpenAI Tool Calling, Anthropic Tool Use, or MCP:

```python
from veriharness import ApprovalLedger, ContractGate, dispatch_tool_call, guarded_tool

@guarded_tool(risk_tier="propose_only", gate=gate, ledger=ledger)
def transfer_funds(args: dict) -> dict: ...

openai_tool = transfer_funds.to_openai_schema()
anthropic_tool = transfer_funds.to_anthropic_schema()
resp = dispatch_tool_call({"transfer_funds": transfer_funds}, llm_tool_call, actor="agent.treasury", resource_id="WIRE-1")
```

## Interactive 3-Minute Chaos Playground (`docs/index.html`)

Open [`docs/index.html`](docs/index.html) (or enable GitHub Pages on `/docs`) to run all **20 adversarial chaos attacks** in-browser with zero installation and compare **Naive Agent (0/20 blocked)** vs **VeriHarness (20/20 blocked)**.

---

## Persistent SQLite WAL Ledger & Live MCP Server (v0.3)

Run VeriHarness directly as a zero-dependency **Model Context Protocol (MCP) JSON-RPC 2.0 stdio server** backed by a persistent SQLite WAL audit ledger (`PersistentApprovalLedger`):

```bash
# Start a fail-closed MCP server backed by SQLite WAL
PYTHONPATH=src python3 -m veriharness.cli mcp-serve --db ./veriharness.db

# Verify SHA-256 hash-chain integrity on disk (exits 1 if tampered)
PYTHONPATH=src python3 -m veriharness.cli verify-db --db ./veriharness.db
```

Drop into Claude Desktop or Cursor (`claude_desktop_config.json` / `.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "veriharness": {
      "command": "python3",
      "args": ["-m", "veriharness.cli", "mcp-serve", "--db", "./veriharness.db"]
    }
  }
}
```

---

## Google Antigravity Plugin Bundle & MCP Apps (`ui://`) (v0.4)

VeriHarness ships a native **Google Antigravity Plugin** under [`.agents/plugins/veriharness/`](.agents/plugins/veriharness/) (`plugin.json`, `mcp_config.json`, `rules/AGENTS.md`, `skills/veriharness-guard/SKILL.md`) plus **MCP Apps (`io.modelcontextprotocol/ui`)** support in `MCPStdioServer`:

- Exposes `ui://veriharness/approval-board` and `ui://veriharness/chaos-report` (`text/html;profile=mcp-app`) for interactive rendering inside Antigravity App.
- Returns both plain-text `content` and `structuredContent` so CLI, Claude Desktop, and Cursor clients work seamlessly without UI iframes.

---

## Honest Scope & Trade-offs (v0.4)

- **SQLite WAL + WORM export included:** Use `ApprovalLedger` for in-memory tests or `PersistentApprovalLedger(db_path)` for durable SQLite WAL storage with `export_worm_bundle()` SHA-256 root digests. Multi-region high-throughput clusters can swap the storage layer behind the same single-write-path contract.
- **Not a replacement for model security or IAM:** Deterministic harnesses shrink the blast radius of hallucinations, rounding drift, and broken workflows, but must be paired with network sandboxing, OAuth/OIDC identity verification, and least-privilege infrastructure IAM.

---

## Author & License

Created by `dbqmdl0`. Released under the [MIT License](LICENSE). See [SECURITY.md](SECURITY.md) and [CONTRIBUTING.md](CONTRIBUTING.md).
