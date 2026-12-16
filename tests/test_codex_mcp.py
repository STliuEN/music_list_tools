import json
import subprocess
import unittest
from pathlib import Path

from scripts.bootstrap import PROJECT_ROOT


class CodexMcpProtocolTests(unittest.TestCase):
    def call_server(self, *messages):
        payload = "".join(json.dumps(message, ensure_ascii=False) + "\n" for message in messages)
        process = subprocess.run(
            [str(PROJECT_ROOT / "envs/linux-x86_64/bin/python"), "scripts/codex_mcp.py"],
            cwd=PROJECT_ROOT,
            input=payload,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(process.stderr, "")
        return [json.loads(line) for line in process.stdout.splitlines() if line.strip()]

    def test_initialize_and_list_tools_are_json_rpc_only(self):
        responses = self.call_server(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        )
        self.assertEqual([response["id"] for response in responses], [1, 2])
        names = {tool["name"] for tool in responses[1]["result"]["tools"]}
        self.assertIn("music_start_separation", names)
        self.assertIn("music_job_status", names)

    def test_path_and_model_allowlists_fail_closed(self):
        responses = self.call_server(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "music_plan_separation", "arguments": {"audio_path": "/etc/passwd"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "music_plan_separation",
                    "arguments": {"audio_path": "input/song.mp4", "model_id": "not-allowlisted"},
                },
            },
        )
        for response in responses:
            self.assertTrue(response["result"]["isError"])

    def test_project_config_registers_stdio_server(self):
        config = (PROJECT_ROOT / ".codex/config.toml").read_text(encoding="utf-8")
        self.assertIn("[mcp_servers.music_tools]", config)
        self.assertIn("scripts/mcp_server.sh", config)


if __name__ == "__main__":
    unittest.main()
