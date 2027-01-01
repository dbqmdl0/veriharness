---
name: veriharness-guard
description: Enforce fail-closed deterministic contracts, single-write-path ApprovalLedger proposals, 20-case chaos benchmarks, and SQLite WAL audit-chain verification via VeriHarness MCP tools.
---

# VeriHarness Guard Skill

Use this skill whenever an agent proposes state changes to regulated operational data (wires, quotas, invoices, inventory) or audits tool safety.

## Standard Workflow
1. **Inspect current state (read-only):** Call `get_resource_state` before proposing any change.
2. **Propose safely (`propose_only`):** Call `propose_wire` with exact string `Decimal` amounts (e.g., `"1250.75"`), a clear `reason` (>= 5 chars), and explicit `resource_id`. Never invoke `direct_write_blocked` tools.
3. **Verify integrity:** Run `PYTHONPATH=src python3 -m veriharness.cli verify-db --db ./veriharness_ledger.db` to confirm the SHA-256 hash chain on disk is intact.
4. **Benchmark regressions:** Run `PYTHONPATH=src python3 -m veriharness.cli bench --format markdown` to confirm 20/20 adversarial chaos cases remain blocked.
