"""Small in-container operations, invoked only by the reviewed native controller."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time


def drop_user():
    if os.getuid() == 0:
        os.setgroups([])
        os.setgid(1000)
        os.setuid(1000)


def command(config, prompt):
    if config["harness"] == "codex":
        overrides = {
            "model_provider": "native_relay",
            "model_providers.native_relay.name": "Native testing relay",
            "model_providers.native_relay.base_url": "http://relay:8080/v1",
            "model_providers.native_relay.wire_api": "responses",
            "model_providers.native_relay.requires_openai_auth": False,
            "model_providers.native_relay.supports_websockets": False,
            "model_providers.native_relay.request_max_retries": 0,
            "model_providers.native_relay.stream_max_retries": 0,
            "model_providers.native_relay.capabilities.remote_compaction": "unsupported",
            "web_search": "disabled",
        }
        if "model_context_tokens" in config:
            overrides["model_context_window"] = config["model_context_tokens"]
        if "reasoning_effort" in config["provider_options"]:
            overrides["model_reasoning_effort"] = config["provider_options"][
                "reasoning_effort"
            ]
        options = [
            item
            for k, v in overrides.items()
            for item in ("-c", f"{k}={json.dumps(v)}")
        ]
        return [
            "codex",
            *options,
            "--ask-for-approval",
            "never",
            "exec",
            "--json",
            "--sandbox",
            config["permissions"].get("sandbox", "workspace-write"),
            "--skip-git-repo-check",
            "--model",
            config["model"],
            prompt,
        ]
    return [
        "claude",
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--permission-mode",
        "dontAsk",
        "--allowedTools",
        ",".join(config["permissions"]["allowed_tools"]),
        "--strict-mcp-config",
        "--mcp-config",
        '{"mcpServers":{}}',
        "--model",
        config["model"],
        prompt,
    ]


def environment(config):
    env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": "/home/agent",
        "CODEX_HOME": "/home/agent/.codex",
        "CLAUDE_CONFIG_DIR": "/home/agent/.claude",
        "PYTHONDONTWRITEBYTECODE": "1",
        "DISABLE_AUTOUPDATER": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "ANTHROPIC_BASE_URL": "http://relay:8080",
        "ANTHROPIC_API_KEY": "relay-only",
        "CLAUDE_CODE_MAX_OUTPUT_TOKENS": str(config["model_max_output_tokens"]),
    }
    if "model_context_tokens" in config:
        env["CLAUDE_CODE_MAX_CONTEXT_TOKENS"] = str(config["model_context_tokens"])
    return env


def manifest(root):
    result = {}
    for path in sorted(root.rglob("*")):
        st = path.lstat()
        if path.is_symlink():
            value = ["link", os.readlink(path), st.st_mode & 0o777]
        elif path.is_file():
            if st.st_size > 16 * 1024 * 1024:
                raise ValueError("protected file exceeds snapshot limit")
            value = [
                "file",
                hashlib.sha256(path.read_bytes()).hexdigest(),
                st.st_mode & 0o777,
            ]
        elif path.is_dir():
            value = ["directory", st.st_mode & 0o777]
        else:
            raise ValueError("unsupported workspace entry")
        result[path.relative_to(root).as_posix()] = value
        if len(result) > 10000:
            raise ValueError("workspace snapshot exceeds entry limit")
    return result


def initialize_codex(config):
    # Native startup creates bundled skills even without a reachable model.
    c = dict(
        config,
        model="offline-initialization",
        permissions={"sandbox": "workspace-write"},
    )
    argv = command(c, "Do not use tools.")
    marker = Path("/home/agent/.codex/skills/.system/.codex-system-skills.marker")
    diagnostics = tempfile.TemporaryFile()
    child = subprocess.Popen(
        argv,
        env=environment(c),
        stdout=subprocess.DEVNULL,
        stderr=diagnostics,
        start_new_session=True,
    )
    try:
        deadline = time.monotonic() + 10
        while (
            not marker.is_file()
            and child.poll() is None
            and time.monotonic() < deadline
        ):
            time.sleep(0.05)
    finally:
        try:
            os.killpg(child.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            child.wait(timeout=2)
        except subprocess.TimeoutExpired:
            os.killpg(child.pid, signal.SIGKILL)
            child.wait(timeout=2)
    diagnostics.seek(0)
    reason = diagnostics.read(4096).decode(errors="replace")
    diagnostics.close()
    if not marker.is_file() or not list(marker.parent.glob("*/SKILL.md")):
        raise ValueError("native bundled skill initialization unavailable: " + reason)


def main():
    action = sys.argv[1]
    config = json.loads(Path("/config/native.json").read_text())
    scenario = json.loads(Path("/config/scenario.json").read_text())
    if action == "prepare":
        # New named volumes may inherit the image WORKDIR's non-root ownership.
        # Own the destination while copying metadata, then transfer to the agent.
        os.chown("/work", 0, 0)
        shutil.copytree("/seed", "/work", dirs_exist_ok=True)
        for root in (Path("/work"), Path("/home/agent")):
            for path in [root, *root.rglob("*")]:
                os.chown(path, 1000, 1000, follow_symlinks=False)
        drop_user()
        os.chdir("/work")
        for home in ("/home/agent/.codex", "/home/agent/.claude"):
            Path(home).mkdir(mode=0o700, parents=True, exist_ok=True)
        for argv in scenario.get("setup", []):
            subprocess.run(
                argv,
                env=environment(config),
                check=True,
                timeout=config["limits"]["scenario_seconds"],
            )
        if config["harness"] == "codex":
            initialize_codex(config)
    elif action == "run":
        drop_user()
        os.chdir("/work")
        os.execvpe(
            command(config, Path("/config/prompt.txt").read_text())[0],
            command(config, Path("/config/prompt.txt").read_text()),
            environment(config),
        )
    elif action == "snapshot":
        drop_user()
        # Real restricted-user reads establish source traversal before execution.
        print(
            json.dumps(
                {
                    "workspace": manifest(Path("/work")),
                    "bundled": manifest(Path("/home/agent/.codex/skills/.system")),
                }
            )
        )
    elif action == "verify":
        drop_user()
        os.chdir("/oracle")
        os.execvpe(scenario["verifier"][0], scenario["verifier"], environment(config))
    else:
        raise ValueError("unknown container operation")


if __name__ == "__main__":
    main()
