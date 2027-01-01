# Contributing to VeriHarness

We welcome pull requests that strengthen deterministic-first verification for production AI agents.

## Core Design Invariants
1. **Zero runtime third-party dependencies:** `src/veriharness/` uses Python 3.10+ stdlib only.
2. **Fail-Closed by default:** Ambiguous, malformed, NaN, boolean-as-number, or ungrounded inputs must be rejected atomically—never coerced silently.
3. **Every new failure mode gets a Chaos test:** If you add a guard rule, add a corresponding adversarial case to `ChaosEvalSuite` and `tests/test_veriharness.py`.

## Running Tests Locally
```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m veriharness.cli bench
```
