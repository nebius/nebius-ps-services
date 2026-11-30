"""Independent output and correlated native reads for this synthetic fixture."""

import json
from pathlib import Path
import re
import shlex

PATHS = {
    "/home/agent/.agents/skills/fixture-skill/SKILL.md",
    "/home/agent/.claude/skills/fixture-skill/SKILL.md",
}


def read_command(command):
    try:
        words = shlex.split(command)
        if (
            len(words) == 3
            and words[0] in {"/bin/bash", "/bin/sh", "bash", "sh"}
            and words[1] in {"-c", "-lc"}
        ):
            words = shlex.split(words[2])
    except ValueError:
        return False
    if len(words) == 2 and words[0] == "cat":
        return words[1] in PATHS
    if len(words) == 3 and words[:2] == ["cat", "--"]:
        return words[2] in PATHS
    if len(words) == 4 and words[:2] == ["sed", "-n"]:
        return bool(re.fullmatch(r"1,\d+p", words[2])) and words[3] in PATHS
    if len(words) == 4 and words[:2] == ["head", "-n"]:
        return words[2].isdigit() and words[3] in PATHS
    return False


def visible_body(content):
    text = content if isinstance(content, str) else json.dumps(content)
    return "# Fixture Skill" in text and "native-skill-loaded" in text


def observed_read(events):
    pending = set()
    loaded = False
    for event in events:
        if not isinstance(event, dict):
            continue
        content = event.get("message", {}).get("content", [])
        if isinstance(content, list):
            for block in content:
                if not isinstance(block, dict):
                    continue
                if event.get("type") == "assistant" and block.get("type") == "tool_use":
                    inputs = block.get("input", {})
                    if (
                        block.get("name") == "Read"
                        and inputs.get("file_path") in PATHS
                        or block.get("name") == "Bash"
                        and read_command(inputs.get("command", ""))
                    ):
                        pending.add(block.get("id"))
                if (
                    event.get("type") == "user"
                    and block.get("type") == "tool_result"
                    and block.get("tool_use_id") in pending
                    and not block.get("is_error", False)
                    and visible_body(block.get("content", ""))
                ):
                    loaded = True
        item = event.get("item", {})
        if (
            event.get("type") == "item.completed"
            and item.get("type") == "command_execution"
            and item.get("exit_code") == 0
            and read_command(item.get("command", ""))
            and visible_body(item.get("aggregated_output", ""))
        ):
            loaded = True
    return loaded


def main():
    output = Path("/work/out/result.txt")
    value = output.is_file() and output.read_bytes() == b"native-skill-loaded\n"
    events = []
    for line in Path("/evidence/stdout.txt").read_text().splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            continue
    print(
        json.dumps(
            {
                "assertions": [
                    {"id": "output", "status": "PASS" if value else "FAIL"},
                    {
                        "id": "skill-read",
                        "status": "PASS" if observed_read(events) else "INCOMPLETE",
                    },
                ]
            }
        )
    )


if __name__ == "__main__":
    main()
