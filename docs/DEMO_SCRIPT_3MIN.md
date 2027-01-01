# VeriHarness v0.3 — 3-Minute Live Demo Script (Show HN / AI Agent & MCP Hackathons)

> **Target Audience:** AI Engineers, MCP Builders, Hackathon Judges, Enterprise Platform Architects
> **Total Runtime:** 3 minutes (zero external API keys, zero third-party dependencies, 100% reproducible)

---

## 0:00 – 0:30 | The Hook (Why 95% of Agent Pilots Stall)
> *"Everyone is wiring LLMs directly to write tools—`transfer_funds()`, `approve_invoice()`, `update_quota()`—and praying a system prompt prevents mistakes. A prompt is a suggestion, not a write boundary. Today I'll show you **VeriHarness v0.3**: a zero-dependency, fail-closed verification harness and live MCP server that blocks 20 out of 20 production agent failure modes in under 2 milliseconds."*

## 0:30 – 1:15 | Live Proof #1: 20-Case Adversarial Chaos Benchmark
Run in terminal (or click **"Run All 20 Chaos Attacks"** live at `https://dbqmdl0.github.io/veriharness/`):

```bash
PYTHONPATH=src python3 -m veriharness.cli bench --format markdown
```

**Narration:**
> *"We inject 20 real failure modes across 5 categories: binary float drift (`0.1 + 0.2`), boolean-as-number coercion, fabricated quotes, silent `null -> 0`, agent self-approval, stale ETag races, prompt/SQL injection, and audit-log tampering. An unprotected agent blocks **0 of 20**. VeriHarness blocks **20 of 20** in **~1.8 milliseconds**."*

## 1:15 – 2:15 | Live Proof #2: Persistent SQLite WAL Ledger & Out-of-Band Tamper Detection
Run:

```bash
PYTHONPATH=src python3 -m veriharness.cli demo
```

Then highlight `PersistentApprovalLedger` + `MCPStdioServer`:
> *"In v0.3, VeriHarness ships with a drop-in SQLite WAL `PersistentApprovalLedger` and a standards-compliant MCP JSON-RPC 2.0 stdio server (`veriharness mcp-serve --db ./veriharness.db`). Autonomous agents can only call `propose_only` tools—direct writes return `DIRECT_WRITE_FORBIDDEN`, self-approval raises `SELF_APPROVAL_FORBIDDEN`, and if anyone alters a single row directly in SQLite, `veriharness verify-db` immediately fails closed with `Tampered event hash`."*

## 2:15 – 3:00 | 5-Line Drop-In Adoption & Call to Action
Show the `@guarded_tool` snippet in `README.md` (`to_openai_schema()`, `to_anthropic_schema()`, `to_mcp_manifest()`):
> *"Wrap any Python tool in 5 lines, drop it into Claude Desktop or Cursor via `mcp-serve`, or test all 20 attacks right now in your browser at `https://dbqmdl0.github.io/veriharness/`. MIT licensed, zero runtime dependencies."*
