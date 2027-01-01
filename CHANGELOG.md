# Changelog

All notable changes to `veriharness` will be documented in this file.

## [0.4.0] - 2027-01-01
### Added
- **MCP Apps (`io.modelcontextprotocol/ui`, SEP-1865) support** in `MCPStdioServer`: advertises UI extension capability, exposes `ui://veriharness/approval-board` and `ui://veriharness/chaos-report` (`text/html;profile=mcp-app`) via `resources/list` and `resources/read`, and returns `structuredContent` alongside plain-text `content` for full backward compatibility with non-UI MCP clients.
- **Native Google Antigravity Plugin Bundle** under `.agents/plugins/veriharness/` (`plugin.json`, `mcp_config.json`, `rules/AGENTS.md`, `skills/veriharness-guard/SKILL.md`).

## [0.3.0] - 2027-01-01
### Added
- `PersistentApprovalLedger` (`veriharness.sqlite_ledger`): drop-in SQLite WAL-backed ledger with disk-verified SHA-256 hash chain and `export_worm_bundle()` compliance export (zero third-party dependencies).
- `MCPStdioServer` & `build_default_mcp_server()` (`veriharness.mcp_server`): standards-compliant Model Context Protocol (JSON-RPC 2.0 over stdio) server for Claude Desktop, Cursor, and MCP clients.
- CLI commands `veriharness mcp-serve [--db path]` and `veriharness verify-db --db path`.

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
