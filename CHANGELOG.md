# Changelog

All notable changes to `veriharness` will be documented in this file.

## [0.2.0] - 2027-01-01
### Added
- `@guarded_tool` decorator and `GuardedTool` wrapper (`veriharness.decorators`) with zero third-party dependencies.
- `to_openai_schema()`, `to_anthropic_schema()`, and `to_mcp_manifest()` schema exporters for drop-in integration with OpenAI Tool Calling, Anthropic Tool Use, and MCP servers.
- `dispatch_tool_call()` fail-closed dispatcher for OpenAI/Anthropic tool-call payloads (including malformed JSON blocking).
- Zero-install interactive 20-attack **Chaos Playground** (`docs/index.html`) ready for GitHub Pages.
- Community governance files (`SECURITY.md`, `CONTRIBUTING.md`, `CHANGELOG.md`).

## [0.1.0] - 2026-12-31
### Added
- Initial public Clean-Room release: `ContractGate`, `ExtractionGuard`, `ApprovalLedger`, `MCPToolRegistry`, and 20-case `ChaosEvalSuite` (`veriharness bench` / `veriharness demo`).
