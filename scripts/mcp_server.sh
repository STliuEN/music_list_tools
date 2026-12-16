#!/usr/bin/env bash
# Path-agnostic launcher for the music_tools stdio MCP server.
# Shared by Codex (.codex/config.toml) and Claude Code (.mcp.json).
# stdout is the JSON-RPC channel: never print anything to it here.

set -euo pipefail

project_root="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
project_python="${project_root}/envs/linux-x86_64/bin/python"

if [[ ! -x "${project_python}" ]]; then
    printf 'music_tools MCP: project environment missing at %s; run `pnpm run env:deploy`.\n' "${project_python}" >&2
    exit 1
fi

cd "${project_root}"
export PYTHONDONTWRITEBYTECODE=1
exec "${project_python}" -B -m app.mcp_server
