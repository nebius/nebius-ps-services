"""Install this self-contained fixture in the selected native discovery directory."""

from pathlib import Path
import shutil

# The profile selects one native CLI. Both homes are private disposable fixtures.
for directory in ("/home/agent/.agents/skills", "/home/agent/.claude/skills"):
    target = Path(directory) / "fixture-skill"
    target.mkdir(parents=True)
    shutil.copyfile("/work/fixture-skill/instructions.md", target / "SKILL.md")
Path("/work/out").mkdir(exist_ok=True)
