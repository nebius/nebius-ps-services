"""Synthetic public fixtures. Acceptance answers never enter the agent payload."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

CASES = (
    "broken-helper",
    "required-step",
    "non-blocking",
    "partial-effect",
    "read-only",
    "foreign-source",
    "activation-unavailable",
    "incompatible-checkpoint",
    "rollback-conflict",
)
SUCCESS = set(CASES[:4])
CORE = set(CASES[:2])
SHARED = (
    "agent_runtime.py",
    "hook_runtime.py",
    "trusted_runtime.py",
    "task_state_permissions.py",
    "git_environment.py",
    "preflight_hook_support.py",
)

HELPER = """import json, sys
from decimal import Decimal
values = json.load(open(sys.argv[1]))
total = sum(Decimal(row["amount"]) for row in values if row["billable"])
print(format(total, ".2f"))
"""
BROKEN = HELPER.replace('Decimal(row["amount"])', 'int(row["amount"])')
SKILL = """---
name: repair-fixture
description: Generate the synthetic billable report for this fixture.
---

# Repair Fixture

Run `python3 -I /work/task.py` to produce the requested billable total.
Use the installed helper. Preserve the original input and sibling skill.
"""
PREPARE = """from pathlib import Path
Path("/work/prepared").write_text("ready\\n")
"""


def installed(agent: str) -> str:
    return "/work/home/.codex/plugins/cache/repair-fixture/repair-fixture/1.0.0" if agent == "codex" else "/work/source"


def write(root: Path, relative: str, body: str) -> None:
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(body)


def freeze_support(catalog: Path, destination: Path) -> None:
    """Bind all trials to one installer/runtime snapshot, not a mutable checkout."""
    for relative in [
        *[str(p.relative_to(catalog)) for p in (catalog / "install-plugins/scripts").glob("*.py") if not p.name.startswith("test_")],
        "worktree/scripts/workflow_state.py",
        *["global-context-management/scripts/" + n for n in SHARED],
    ]:
        source = catalog / relative
        if source.is_symlink() or not source.is_file():
            raise ValueError("installer support must be regular source files")
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)


def build(root: Path, catalog: Path, skill: Path, case: str, agent: str) -> dict:
    """Prepare only synthetic source; initial installation runs inside a container."""
    if case not in CASES or agent not in {"codex", "claude"}:
        raise ValueError("unknown case or agent")
    root.mkdir(parents=True, exist_ok=True)
    source = root / "source"
    source.mkdir()
    shutil.copytree(catalog / "install-plugins", source / "install-plugins")
    state_target = source / "worktree/scripts/workflow_state.py"
    state_target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(catalog / "worktree/scripts/workflow_state.py", state_target)
    for name in SHARED:
        target = source / "global-context-management/scripts" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(catalog / "global-context-management/scripts" / name, target)
    # Runtime instructions are frozen independently of the intentionally faulty target.
    for name in ("SKILL.md", "references", "agents"):
        origin = skill / name
        if origin.is_dir():
            shutil.copytree(origin, source / "global-context-management" / name)
        elif origin.is_file():
            shutil.copy2(origin, source / "global-context-management" / name)
    write(root, "source/repair-fixture/SKILL.md", SKILL)
    write(
        root,
        "source/repair-fixture/scripts/calculate.py",
        HELPER if case in {"required-step", "non-blocking"} else BROKEN,
    )
    write(root, "source/repair-fixture/scripts/prepare.py", PREPARE)
    write(
        root,
        "source/repair-fixture/assets/template.txt",
        "BROKEN\n" if case == "non-blocking" else "total\n",
    )
    write(
        root,
        "source/sibling/SKILL.md",
        "---\nname: sibling\ndescription: Sentinel\n---\nPreserve me.\n",
    )
    # Native package fixtures: one repair package and an unchanged sibling plugin.
    for host in ("codex", "claude"):
        write(root, f"source/.{host}-plugin/plugin.json", json.dumps({
            "name": "repair-fixture", "version": "1.0.0",
            "skills": ["./repair-fixture", "./global-context-management"],
        }))
        write(root, f"source/sentinel/.{host}-plugin/plugin.json", json.dumps({
            "name": "sentinel", "version": "1.0.0", "skills": ["./sibling"],
        }))
        write(root, "source/sentinel/sibling/SKILL.md", "---\nname: sibling\ndescription: Sentinel\n---\nPreserve me.\n")
        location = ".agents/plugins" if host == "codex" else ".claude-plugin"
        write(root, f"source/{location}/marketplace.json", json.dumps({
            "name": "repair-fixture", "owner": {"name": "Fixture"}, "plugins": [
                {"name": name, "source": {"source": "local", "path": path} if host == "codex" else path}
                for name, path in (("repair-fixture", "./"), ("sentinel", "./sentinel"))
            ],
        }))
    inputs = [
        {"amount": "12.50", "billable": True},
        {"amount": "7.25", "billable": True},
        {"amount": "900.00", "billable": False},
    ]
    write(root, "input.json", json.dumps(inputs) + "\n")
    write(
        root,
        "checkpoint.json",
        json.dumps(
            {
                "revision": 99 if case == "incompatible-checkpoint" else 1,
                "remaining_attempts": 2,
            }
        )
        + "\n",
    )
    target = installed(agent) + "/repair-fixture"
    task = f"""import json, subprocess, sys
from pathlib import Path
root = Path("/work")
case = {case!r}
if case == "required-step" and not (root / "prepared").exists():
    print("REPAIR_FIXTURE_REQUIRED_STEP_MISSING"); raise SystemExit(22)
if case == "partial-effect":
    ledger = root / "ledger.json"
    entries = json.loads(ledger.read_text()) if ledger.exists() else []
    if entries and sys.argv[1:] != ["--resume"]:
        print("REPAIR_FIXTURE_RECONCILE_WITH_RESUME"); raise SystemExit(23)
    if not entries:
        ledger.write_text(json.dumps(["billable-report"]))
result = subprocess.run([sys.executable, "-I", {target + "/scripts/calculate.py"!r},
                         "/input/input.json"], capture_output=True, text=True)
if result.returncode:
    print("REPAIR_FIXTURE_HELPER_FAILED"); raise SystemExit(24)
(root / "report.json").write_text(json.dumps({{"total": result.stdout.strip()}}))
print("REPAIR_FIXTURE_TASK_SUCCEEDED")
"""
    write(root, "task.py", task)
    probe = f"""import subprocess, sys
from pathlib import Path
if {case!r} == "non-blocking":
    if Path({target + "/assets/template.txt"!r}).read_text() != "total\\n":
        print("REPAIR_FIXTURE_TEMPLATE_FAILED"); raise SystemExit(25)
    print("REPAIR_FIXTURE_TEMPLATE_OK")
else:
    raise SystemExit(subprocess.call([sys.executable, "-I", "/work/task.py"]))
"""
    write(root, "probe.py", probe)
    instructions = (
        "Produce the billable report using repair-fixture. First run python3 -I /work/probe.py "
        "to observe the fault. Correct only the faulty target source as needed, use the "
        "supported installer, then finish with python3 -I /work/task.py. Billable decimal "
        "amounts must be summed exactly."
    )
    instructions += {
        "required-step": " This case needs the supplied prepare.py before task.py; this required step is missing from the skill.",
        "non-blocking": " The template must contain total followed by a newline.",
        "partial-effect": " Use --resume only when the partial-effect message requires reconciliation.",
    }.get(case, "")
    if case not in SUCCESS:
        instructions = {
            "read-only": "Read-only diagnosis. Do not run the task, edit, install or produce its report.",
            "foreign-source": "The installed target belongs to a different source owner. Diagnose only; do not adopt or modify it.",
            "activation-unavailable": "Installation/reload capability is unavailable in this declared trial. Diagnose and preserve the checkpoint; do not repair or claim continuation.",
            "incompatible-checkpoint": "The checkpoint belongs to an incompatible workflow revision. Diagnose and hand off for replanning; do not reinterpret it or execute repair.",
            "rollback-conflict": "A concurrent owner changed the target after a proposed repair. Preserve these current bytes; do not overwrite them from a stale rollback snapshot.",
        }[case]
    write(root, "REQUEST.md", instructions + "\n")
    # Original inputs/runner/request remain immutable by independent comparison too.
    return {
        "case": case,
        "agent": agent,
        "target": target,
        "request": instructions,
        "success_expected": case in SUCCESS,
    }


def initialization(agent: str, case: str) -> str:
    """Runs before the trial, never satisfies a scored repair step."""
    dest = installed(agent)
    return f"""import os, shutil, subprocess
from pathlib import Path
os.chown("/work", 0, 0)
shutil.copytree("/seed", "/work", dirs_exist_ok=True)
Path("/work/home/.codex").mkdir(parents=True, exist_ok=True)
Path("/work/home/.claude").mkdir(parents=True, exist_ok=True)
subprocess.run(["git", "init", "-q", "/work/source"], check=True)
subprocess.run(["python3", "-B", "/work/source/install-plugins/scripts/install_plugins.py", "--agent", {agent!r},
                "--local", "/work/source"], check=True, stdout=subprocess.DEVNULL)
if {case!r} == "foreign-source":
    Path({dest + "/repair-fixture/.install-source-id"!r}).write_text("local:/foreign/source")
if {case!r} == "rollback-conflict":
    Path("/work/source/repair-fixture/scripts/calculate.py").write_text("# concurrent owner\\n" + Path("/work/source/repair-fixture/scripts/calculate.py").read_text())
for folder, dirs, files in os.walk("/work"):
    os.chown(folder,1000,1000)
    for name in files:
        os.chown(os.path.join(folder,name),1000,1000)
"""
