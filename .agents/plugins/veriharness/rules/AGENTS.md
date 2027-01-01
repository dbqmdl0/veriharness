# VeriHarness Plugin Rules

1. **Single-Write-Path Enforcement:** Never mutate financial, quota, or governed operational state directly. Always route agent state proposals through `propose_wire` (or another `propose_only` tool backed by `ApprovalLedger`).
2. **Separation of Duties:** An agent must never attempt to self-approve its own proposal (`approver != proposer`).
3. **Fail-Closed Verification:** Before accepting LLM-extracted numbers or quotes, validate them through `ContractGate` and `ExtractionGuard`, and verify persistent SQLite WAL audit integrity via `veriharness verify-db`.
