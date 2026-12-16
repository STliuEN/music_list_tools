"""Generate project-local registrations for both hosts, without installing anything."""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

def configure(target, service_root, host="windows", distro="Ubuntu"):
    target = target.resolve()
    service_root = service_root.resolve()
    launcher = service_root / "scripts/mcp_server.sh"
    if not launcher.is_file():
        raise ValueError(f"Missing launcher: {launcher}")
    command = "wsl.exe" if host == "windows" else "bash"
    args = ["-d", distro, "--", "bash", str(launcher)] if host == "windows" else [str(launcher)]
    config = target / ".mcp.json"
    data = json.loads(config.read_text()) if config.exists() else {}
    data.setdefault("mcpServers", {})["music_tools"] = dict(type="stdio", command=command, args=args)
    config.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    codex = target / ".codex/config.toml"
    codex.parent.mkdir(parents=True, exist_ok=True)
    text = codex.read_text() if codex.exists() else ""
    # Replace only this service and the legacy duplicate, preserving unrelated tables.
    import re
    text = re.sub(r"(?ms)^\[mcp_servers\.(?:music_tools|music_tools_wsl)(?:\.[^\]]+)?\]\s*\n.*?(?=^\[|\Z)", "", text)
    text = text.rstrip() + "\n\n[mcp_servers.music_tools]\ncommand = " + json.dumps(command) + "\nargs = " + json.dumps(args) + "\n"
    text += "\n# Override the previous user-level duplicate in this project.\n[mcp_servers.music_tools_wsl]\nenabled = false\n"
    codex.write_text(text.lstrip())
    return command, args

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", choices=["windows", "linux"], default="windows")
    parser.add_argument("--distro", default="Ubuntu")
    parser.add_argument("--target", type=Path, default=ROOT)
    parser.add_argument("--service-root", type=Path, default=ROOT)
    args = parser.parse_args()
    print(configure(args.target, args.service_root, args.host, args.distro))
