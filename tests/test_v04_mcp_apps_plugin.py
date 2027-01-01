"""Tests for VeriHarness v0.4 MCP Apps (ui://) and Antigravity Plugin Bundle."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from veriharness.mcp_server import (
    MCP_APP_MIME_TYPE,
    MCP_APPS_EXTENSION_ID,
    UI_APPROVAL_BOARD_URI,
    UI_CHAOS_REPORT_URI,
    build_default_mcp_server,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_DIR = REPO_ROOT / ".agents" / "plugins" / "veriharness"


class TestMCPAppsAndAntigravityPlugin(unittest.TestCase):
    def test_mcp_apps_capabilities_resources_and_structured_content(self) -> None:
        server, _ = build_default_mcp_server(db_path=None)

        init_reply = server.handle_message(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}))
        assert init_reply is not None
        caps = init_reply["result"]["capabilities"]
        self.assertIn("resources", caps)
        self.assertIn(MCP_APPS_EXTENSION_ID, caps["extensions"])

        list_res = server.handle_message(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "resources/list"}))
        assert list_res is not None
        uris = {r["uri"]: r["mimeType"] for r in list_res["result"]["resources"]}
        self.assertEqual(uris[UI_APPROVAL_BOARD_URI], MCP_APP_MIME_TYPE)
        self.assertEqual(uris[UI_CHAOS_REPORT_URI], MCP_APP_MIME_TYPE)

        board = server.handle_message(
            json.dumps({"jsonrpc": "2.0", "id": 3, "method": "resources/read", "params": {"uri": UI_APPROVAL_BOARD_URI}})
        )
        assert board is not None
        self.assertIn("ApprovalLedger", board["result"]["contents"][0]["text"])

        chaos = server.handle_message(
            json.dumps({"jsonrpc": "2.0", "id": 4, "method": "resources/read", "params": {"uri": UI_CHAOS_REPORT_URI}})
        )
        assert chaos is not None
        self.assertIn("20 / 20", chaos["result"]["contents"][0]["text"])

        bad_uri = server.handle_message(
            json.dumps({"jsonrpc": "2.0", "id": 5, "method": "resources/read", "params": {"uri": "ui://unknown"}})
        )
        assert bad_uri is not None
        self.assertEqual(bad_uri["error"]["code"], -32602)

        tools_list = server.handle_message(json.dumps({"jsonrpc": "2.0", "id": 6, "method": "tools/list"}))
        assert tools_list is not None
        self.assertEqual(tools_list["result"]["tools"][0]["_meta"]["ui"]["resourceUri"], UI_APPROVAL_BOARD_URI)

        call_res = server.handle_message(
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 7,
                    "method": "tools/call",
                    "params": {
                        "name": "get_resource_state",
                        "arguments": {"actor": "agent.agy", "resource_id": "WIRE-1"},
                    },
                }
            )
        )
        assert call_res is not None
        self.assertIn("structuredContent", call_res["result"])
        self.assertTrue(call_res["result"]["structuredContent"]["ok"])

    def test_antigravity_plugin_bundle_files_and_schema(self) -> None:
        plugin_json = json.loads((PLUGIN_DIR / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(plugin_json["name"], "veriharness")
        self.assertTrue(plugin_json["homepage"].startswith("https://"))
        self.assertTrue(plugin_json["repository"].startswith("https://"))

        mcp_cfg = json.loads((PLUGIN_DIR / "mcp_config.json").read_text(encoding="utf-8"))
        srv = mcp_cfg["mcpServers"]["veriharness"]
        self.assertEqual(srv["command"], "python3")
        self.assertIn("mcp-serve", srv["args"])

        self.assertTrue((PLUGIN_DIR / "rules" / "AGENTS.md").is_file())
        skill_md = (PLUGIN_DIR / "skills" / "veriharness-guard" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("name: veriharness-guard", skill_md)


if __name__ == "__main__":
    unittest.main()
