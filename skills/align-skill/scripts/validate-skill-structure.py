#!/usr/bin/env python3
"""Validate Codex/Agent skill folder structure without network access."""

from __future__ import annotations

import argparse
import csv
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from skill_frontmatter import (
    FormatError,
    frontmatter,
    read_text,
    standard_name,
    validate_fields,
    yaml_mapping,
)
from skill_resources import referenced_paths

KNOWN_OPTIONAL_DIRS = {"agents", "assets", "evals", "references", "scripts"}
NAME_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")
FENCE_RE = re.compile(r"^(?P<indent> {0,3})(?P<marker>`{3,}|~{3,})(?P<rest>.*)$")
HELP_HEADING = "## Help"
HELP_REQUIRED_SNIPPETS = (
    "return concise help and stop",
    "before any workflow step",
    "purpose",
    "invocation policy",
    "exact usage for every public action",
    "describe each public action, positional argument, and flag",
    "in one concise line",
    "-h, --help",
    "documented public interface",
    "no additional public flags",
    "internal or coordinator-only skills",
    "no standalone public workflow action exists",
    "selected `skill.md` is loaded",
    "report-only",
    "do not call any additional tools",
    "inspect project state",
    "modify files",
    "private state",
    "git",
    "external systems",
    "private helper actions or flags",
    "workflow authorization",
)
HELP_MAX_WORDS = 120
LEARNING_LOOP_HEADING = "\n## Learning Loop\n"
LEARNING_LOOP_REQUIRED_SNIPPETS = (
    "capture durable, reusable, public-safe learnings",
    "contract allows source edits",
    "narrowest appropriate surface",
    "read-only/report-only",
    "Do not capture secrets",
    "unverified/vendor-specific claims",
    "report that it was skipped",
)
STATEFUL_WORKFLOW_REQUIRED_HEADINGS = (
    "## Purpose",
    "## When To Use",
    "## When Not To Use",
    "## Inputs",
    "## Required Reads",
    "## Writes",
    "## Process",
    "## Idempotency",
    "## Failure Handling",
    "## Must Not",
    "## Completion Criteria",
    "## Output Contract",
)
OPENAI_METADATA_RELATIVE_PATH = "agents/openai.yaml"
WRONG_OPENAI_METADATA_FILENAME = "agents.openai.yaml"
TRIGGER_EVAL_RELATIVE_PATH = "evals/trigger-prompts.csv"
LEGACY_TRIGGER_EVAL_RELATIVE_PATH = "evals/trigger-prompts.md"
TRIGGER_EVAL_HEADER = ("id", "should_trigger", "prompt")
MIN_TRIGGER_CASES_PER_LABEL = 3
SKILL_MD_LINE_BUDGET = 500
EXPLICIT_INVOCATION_DESCRIPTION_MARKERS = (
    "use only when explicitly asked",
    "use only when explicitly invoked",
    "use only when the user explicitly asks",
    "use only when the user explicitly requests",
    "use only when user explicitly asks",
    "use only when user explicitly requests",
    "use when the user explicitly asks",
    "use when the user explicitly requests",
    "use only after explicit user request",
    "use only by explicit invocation",
    "must be explicitly invoked",
    "requires explicit invocation",
    "explicit invocation required",
)
EXPLICIT_INVOCATION_SECTION_MARKERS = (
    "allow_implicit_invocation: false",
    "must be explicitly invoked",
    "requires explicit invocation",
    "explicit invocation required",
    "do not implicitly invoke",
)
EXPLICIT_ONLY_SKILL_NAMES = {
    "agent-nebius-auth-setup",
    "attach-ubuntu",
    "code-info",
    "config-codex",
    "create-pr",
    "install-grafana-mcp-for-nebius",
    "merge-pr",
    "publish-helm",
    "publish-image",
    "publish-release",
    "review-pr",
}


@dataclass
class SkillResult:
    path: Path
    failures: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    extensions: list[str] = field(default_factory=list)
    standard_fields: str = "NOT_CHECKED"
    strict_conformity: str = "NOT_CHECKED"

    @property
    def ok(self) -> bool:
        return not self.failures


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Validate a single skill folder or a folder containing multiple "
            "skills. Requires scripts/requirements.txt and performs no "
            "network calls."
        ),
        epilog=(
            "Examples:\n"
            "  python3 scripts/validate-skill-structure.py .\n"
            "  python3 scripts/validate-skill-structure.py --require-evals .\n"
            "  python3 scripts/validate-skill-structure.py skills/align-skill\n"
            "  python3 scripts/validate-skill-structure.py skills/"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "targets",
        nargs="+",
        type=Path,
        help="Skill folder or parent folder containing skill folders.",
    )
    parser.add_argument("--agent", choices=("core", "codex", "claude"),
                        default="core", help="Host checks; independent of the standards/repository policy.")
    parser.add_argument("--policy", choices=("agentskills", "repository"),
                        default="repository", help="Standard fields only, or add repository conventions (default).")
    parser.add_argument(
        "--profile",
        choices=("basic", "stateful-workflow"),
        default="basic",
        help=(
            "Optional validation profile. basic uses the selected policy. "
            "stateful-workflow additionally "
            "requires the standard state-machine skill sections."
        ),
    )
    parser.add_argument(
        "--require-evals",
        action="store_true",
        help=(
            "Require each selected skill to provide the canonical "
            "evals/trigger-prompts.csv suite. Repository policy also validates "
            "existing canonical suites when this flag is omitted."
        ),
    )
    return parser.parse_args(argv)


def read_frontmatter(skill_md: Path, result: SkillResult) -> dict:
    try:
        return frontmatter(skill_md)
    except FormatError as exc:
        result.failures.append(f"SKILL.md: {exc}")
        return {}


def is_valid_name(name: str) -> bool:
    return (
        bool(NAME_RE.fullmatch(name))
        and "--" not in name
        and len(name) <= 64
        and not name.startswith("-")
        and not name.endswith("-")
    )


def extract_learning_loop_section(skill_text: str) -> str | None:
    start = skill_text.find(LEARNING_LOOP_HEADING)
    if start == -1:
        return None

    section_start = start + len(LEARNING_LOOP_HEADING)
    next_heading = skill_text.find("\n## ", section_start)
    if next_heading == -1:
        return skill_text[section_start:]
    return skill_text[section_start:next_heading]


def canonical_help_body(name: str) -> str:
    return f"""For `${name} --help` or `${name} -h` (including native Claude forms), return concise help and stop before
any workflow step. State the purpose and invocation policy. Show exact usage
for every public action. Describe each public action, positional
argument, and flag in one concise line, including `-h, --help`; say "No
additional public flags" when there are no others. Use only the documented
public interface. For internal or coordinator-only skills, state that boundary
and that no standalone public workflow action exists. After the selected
`SKILL.md` is loaded, help is report-only: do not call any additional tools,
inspect project state, or modify files, private state, Git, or external systems.
Never expose private helper actions or flags or treat help as workflow
authorization."""


def scan_markdown_sections(
    markdown_text: str,
    heading: str,
) -> tuple[list[str], list[tuple[int, str]], list[int]]:
    lines = markdown_text.splitlines()
    sections: list[str] = []
    headings: list[tuple[int, str]] = []
    heading_indexes: list[int] = []
    current_section: list[str] | None = None
    in_fence = False
    fence_character = ""
    fence_length = 0

    for index, line in enumerate(lines):
        fence_match = FENCE_RE.match(line)
        if in_fence:
            if current_section is not None:
                current_section.append(line)
            if fence_match:
                marker = fence_match.group("marker")
                if (
                    marker[0] == fence_character
                    and len(marker) >= fence_length
                    and not fence_match.group("rest").strip()
                ):
                    in_fence = False
                    fence_character = ""
                    fence_length = 0
            continue

        if fence_match:
            marker = fence_match.group("marker")
            rest = fence_match.group("rest")
            if marker[0] == "`" and "`" in rest:
                if current_section is not None:
                    current_section.append(line)
                continue
            in_fence = True
            fence_character = marker[0]
            fence_length = len(marker)
            if current_section is not None:
                current_section.append(line)
            continue

        if line.startswith("## "):
            headings.append((index, line))
            if current_section is not None:
                sections.append("\n".join(current_section).strip())
                current_section = None
            if line == heading:
                heading_indexes.append(index)
                current_section = []
            continue

        if current_section is not None:
            current_section.append(line)

    if current_section is not None:
        sections.append("\n".join(current_section).strip())

    return sections, headings, heading_indexes


def content_before_help(markdown_text: str, help_index: int) -> list[str]:
    lines = markdown_text.splitlines()
    body_start = 0
    if lines and lines[0].strip() == "---":
        for index, line in enumerate(lines[1:], start=1):
            if line.strip() == "---":
                body_start = index + 1
                break

    significant: list[str] = []
    in_comment = False
    for line in lines[body_start:help_index]:
        stripped = line.strip()
        if in_comment:
            if "-->" in stripped:
                in_comment = False
            continue
        if stripped.startswith("<!--"):
            if "-->" not in stripped:
                in_comment = True
            continue
        if stripped:
            significant.append(stripped)

    if not significant:
        return ["missing skill title"]
    if not significant[0].startswith("# "):
        return ["first body element is not the skill title"]
    return significant[1:]


def normalize_help_body(text: str) -> str:
    return " ".join(text.split())


def validate_help_contract(
    skill_text: str,
    *,
    name: str,
    result: SkillResult,
) -> None:
    sections, headings, heading_indexes = scan_markdown_sections(
        skill_text,
        HELP_HEADING,
    )
    if not sections:
        result.failures.append("SKILL.md is missing ## Help")
        return
    if len(sections) != 1:
        result.failures.append("SKILL.md must contain exactly one ## Help section")
        return
    if headings and headings[0][1] != HELP_HEADING:
        result.failures.append(
            "## Help must be the first top-level section so help short-circuits "
            "before workflow instructions"
        )
    if heading_indexes and content_before_help(skill_text, heading_indexes[0]):
        result.failures.append(
            "## Help must immediately follow the skill title; executable prose or "
            "lower-level headings are not allowed before it"
        )

    help_section = sections[0]
    help_lower = " ".join(help_section.casefold().split())
    for invocation in (f"${name} --help", f"${name} -h"):
        if f"`{invocation}`" not in help_section:
            result.failures.append(f"## Help is missing exact invocation: {invocation}")
    for snippet in HELP_REQUIRED_SNIPPETS:
        if snippet not in help_lower:
            result.failures.append(f"## Help is missing required text: {snippet}")
    if normalize_help_body(help_section) != normalize_help_body(
        canonical_help_body(name)
    ):
        result.failures.append(
            "## Help must match the canonical report-only contract for this skill"
        )
    word_count = len(help_section.split())
    if word_count > HELP_MAX_WORDS:
        result.failures.append(
            f"## Help must stay concise: {word_count} words exceeds {HELP_MAX_WORDS}"
        )


def validate_stateful_workflow_profile(skill_text: str, result: SkillResult) -> None:
    for heading in STATEFUL_WORKFLOW_REQUIRED_HEADINGS:
        if f"\n{heading}\n" not in f"\n{skill_text}\n":
            result.failures.append(
                f"stateful-workflow profile missing required heading: {heading}"
            )


def extract_markdown_section(markdown_text: str, heading: str) -> str | None:
    haystack = f"\n{markdown_text}"
    needle = f"\n{heading}\n"
    start = haystack.find(needle)
    if start == -1:
        return None
    section_start = start + len(needle)
    next_heading = haystack.find("\n## ", section_start)
    if next_heading == -1:
        return haystack[section_start:]
    return haystack[section_start:next_heading]


def skill_declares_explicit_invocation(description: str, skill_text: str) -> bool:
    description_lower = description.lower()
    if any(
        marker in description_lower
        for marker in EXPLICIT_INVOCATION_DESCRIPTION_MARKERS
    ):
        return True

    invocation_policy = extract_markdown_section(skill_text, "## Invocation Policy")
    if invocation_policy is None:
        return False
    policy_lower = invocation_policy.lower()
    return any(marker in policy_lower for marker in EXPLICIT_INVOCATION_SECTION_MARKERS)


def expected_implicit_invocation(name: str, description: str, skill_text: str) -> str:
    if (
        name in EXPLICIT_ONLY_SKILL_NAMES
        or skill_declares_explicit_invocation(description, skill_text)
    ):
        return "false"
    return "true"


def validate_openai_metadata_policy(
    skill_dir: Path,
    *,
    name: str,
    description: str,
    skill_text: str,
    result: SkillResult,
    required: bool = True,
    repository: bool = True,
) -> None:
    metadata_path = skill_dir / OPENAI_METADATA_RELATIVE_PATH
    if metadata_path.parent.is_symlink():
        result.failures.append("agents/ metadata directory must not be a symlink")
        return
    if not metadata_path.exists():
        if (skill_dir / WRONG_OPENAI_METADATA_FILENAME).exists():
            result.failures.append(
                "found agents.openai.yaml; OpenAI metadata must live at "
                f"{OPENAI_METADATA_RELATIVE_PATH}"
            )
            return
        if not required:
            return
        result.failures.append(
            f"missing {OPENAI_METADATA_RELATIVE_PATH} metadata with "
            "policy.allow_implicit_invocation"
        )
        return
    if not metadata_path.is_file():
        result.failures.append(
            f"{OPENAI_METADATA_RELATIVE_PATH} exists but is not a file"
        )
        return

    try:
        metadata = yaml_mapping(read_text(metadata_path))
    except FormatError as exc:
        result.failures.append(f"{OPENAI_METADATA_RELATIVE_PATH}: {exc}")
        return
    policy_data = metadata.get("policy", {})
    if not isinstance(policy_data, dict):
        result.failures.append("OpenAI policy must be a mapping")
        return
    value = policy_data.get("allow_implicit_invocation")
    if "allow_implicit_invocation" not in policy_data:
        if repository:
            result.failures.append(f"{OPENAI_METADATA_RELATIVE_PATH} is missing policy.allow_implicit_invocation")
        return
    if type(value) is not bool:
        result.failures.append("policy.allow_implicit_invocation must be lowercase true or false (YAML boolean)")
        return
    if repository:
        expected = expected_implicit_invocation(name, description, skill_text)
        if value != (expected == "true"):
            result.failures.append(f"policy.allow_implicit_invocation must be {expected} for {skill_dir.name} based on the skill name and explicit-only workflow contract")


def validate_claude_policy(metadata: dict, *, name: str,
                           description: str, skill_text: str,
                           result: SkillResult) -> None:
    internal = metadata.get("user-invocable") is False
    if internal:
        if metadata.get("user-invocable") is not False:
            result.failures.append("coordinator-only skills require user-invocable: false")
        if metadata.get("disable-model-invocation") is True:
            result.failures.append("coordinator-only skills must permit verified coordinator routing")
        if "verified workflow context" not in skill_text.lower():
            result.failures.append("coordinator-only skills require a verified workflow context guard")
    elif expected_implicit_invocation(name, description, skill_text) == "false":
        if metadata.get("disable-model-invocation") is not True:
            result.failures.append("explicit-only skills require disable-model-invocation: true")


def validate_trigger_evals(
    skill_dir: Path,
    *,
    require_evals: bool,
    result: SkillResult,
) -> None:
    eval_path = skill_dir / TRIGGER_EVAL_RELATIVE_PATH
    legacy_path = skill_dir / LEGACY_TRIGGER_EVAL_RELATIVE_PATH

    current_path = skill_dir
    for path_part in Path(TRIGGER_EVAL_RELATIVE_PATH).parts:
        current_path /= path_part
        if current_path.is_symlink():
            result.failures.append(
                f"{TRIGGER_EVAL_RELATIVE_PATH} must be a target-owned regular "
                "file; symlinks are not allowed"
            )
            return

    if not eval_path.exists():
        if require_evals:
            detail = (
                f"; {LEGACY_TRIGGER_EVAL_RELATIVE_PATH} does not satisfy the "
                "canonical CSV contract"
                if legacy_path.exists()
                else ""
            )
            result.failures.append(
                f"missing required {TRIGGER_EVAL_RELATIVE_PATH}{detail}"
            )
        return

    try:
        resolved_skill_dir = skill_dir.resolve(strict=True)
        resolved_eval_path = eval_path.resolve(strict=True)
    except OSError as exc:
        result.failures.append(
            f"cannot resolve {TRIGGER_EVAL_RELATIVE_PATH}: {exc}"
        )
        return

    if not resolved_eval_path.is_relative_to(resolved_skill_dir):
        result.failures.append(
            f"{TRIGGER_EVAL_RELATIVE_PATH} must remain inside the skill directory"
        )
        return

    if not eval_path.is_file():
        result.failures.append(f"{TRIGGER_EVAL_RELATIVE_PATH} is not a file")
        return

    if require_evals and legacy_path.exists():
        result.failures.append(
            "strict eval validation rejects dual trigger authorities: "
            f"{TRIGGER_EVAL_RELATIVE_PATH} and "
            f"{LEGACY_TRIGGER_EVAL_RELATIVE_PATH}"
        )

    seen_ids: dict[str, int] = {}
    seen_prompts: dict[str, int] = {}
    label_counts = {"true": 0, "false": 0}

    try:
        with eval_path.open(encoding="utf-8", newline="") as stream:
            reader = csv.reader(stream, strict=True)
            header = next(reader, None)
            if header is None or tuple(header) != TRIGGER_EVAL_HEADER:
                expected = ",".join(TRIGGER_EVAL_HEADER)
                result.failures.append(
                    f"{TRIGGER_EVAL_RELATIVE_PATH} must use exact header: {expected}"
                )
                return

            for row_number, row in enumerate(reader, start=2):
                if len(row) != len(TRIGGER_EVAL_HEADER):
                    result.failures.append(
                        f"{TRIGGER_EVAL_RELATIVE_PATH} row {row_number} must "
                        "contain exactly 3 columns"
                    )
                    continue

                case_id, label, prompt = (value.strip() for value in row)
                if not case_id:
                    result.failures.append(
                        f"{TRIGGER_EVAL_RELATIVE_PATH} row {row_number} "
                        "has a blank id"
                    )
                elif case_id in seen_ids:
                    result.failures.append(
                        f"{TRIGGER_EVAL_RELATIVE_PATH} rows "
                        f"{seen_ids[case_id]} and {row_number} have duplicate ids"
                    )
                else:
                    seen_ids[case_id] = row_number

                if label not in label_counts:
                    result.failures.append(
                        f"{TRIGGER_EVAL_RELATIVE_PATH} row {row_number} "
                        "should_trigger must be lowercase true or false"
                    )
                else:
                    label_counts[label] += 1

                if not prompt:
                    result.failures.append(
                        f"{TRIGGER_EVAL_RELATIVE_PATH} row {row_number} "
                        "has a blank prompt"
                    )
                elif prompt in seen_prompts:
                    result.failures.append(
                        f"{TRIGGER_EVAL_RELATIVE_PATH} rows "
                        f"{seen_prompts[prompt]} and {row_number} have duplicate "
                        "prompts"
                    )
                else:
                    seen_prompts[prompt] = row_number
    except (OSError, UnicodeError, csv.Error) as exc:
        result.failures.append(
            f"cannot read {TRIGGER_EVAL_RELATIVE_PATH}: {exc}"
        )
        return

    for label in ("true", "false"):
        count = label_counts[label]
        if count < MIN_TRIGGER_CASES_PER_LABEL:
            result.failures.append(
                f"{TRIGGER_EVAL_RELATIVE_PATH} needs at least "
                f"{MIN_TRIGGER_CASES_PER_LABEL} {label} cases; found {count}"
            )


def validate_skill(
    skill_dir: Path,
    *,
    profile: str = "basic",
    agent: str = "core",
    policy: str = "repository",
    require_evals: bool = False,
) -> SkillResult:
    result = SkillResult(path=skill_dir)
    skill_md = skill_dir / "SKILL.md"

    if not skill_md.exists():
        result.failures.append("missing SKILL.md")
        return result
    if not skill_md.is_file():
        result.failures.append("SKILL.md exists but is not a file")
        return result

    metadata = read_frontmatter(skill_md, result)
    field_failures, extension_failures, result.extensions = validate_fields(metadata)
    result.failures.extend(field_failures)
    result.standard_fields = "FAIL" if result.failures else "PASS"
    result.failures.extend(extension_failures)
    result.strict_conformity = "FAIL" if result.failures else ("EXTENSIONS" if result.extensions else "PASS")
    if not metadata and result.failures:
        return result
    repository = policy == "repository"
    name = metadata.get("name", "")
    description = metadata.get("description", "")
    if not isinstance(name, str) or not isinstance(description, str):
        return result

    if not name:
        result.failures.append("front matter is missing name")
    elif not (is_valid_name(name) if repository else standard_name(name)):
        result.failures.append(
            "name must be lowercase alphanumeric with single hyphens, "
            "1-64 characters, and no leading or trailing hyphen"
        )
    elif name != skill_dir.name:
        result.failures.append(
            "front matter name does not match the parent folder"
        )

    if not description:
        result.failures.append("front matter is missing description")
    elif len(description) > 1024:
        result.failures.append("description exceeds 1024 characters")

    try:
        skill_text = read_text(skill_md)
    except FormatError as exc:
        result.failures.append(f"cannot read SKILL.md: {exc}")
        skill_text = ""

    line_count = len(skill_text.splitlines())
    if line_count > SKILL_MD_LINE_BUDGET:
        result.warnings.append(
            f"SKILL.md has {line_count} lines; review progressive disclosure "
            f"above the {SKILL_MD_LINE_BUDGET}-line budget"
        )

    if name:
        validate_openai_metadata_policy(
            skill_dir,
            name=name,
            description=description,
            skill_text=skill_text,
            result=result,
            required=repository and agent == "codex",
            repository=repository,
        )
        if repository and agent == "claude":
            validate_claude_policy(metadata, name=name, description=description,
                                   skill_text=skill_text, result=result)
        if repository and skill_text:
            validate_help_contract(skill_text, name=name, result=result)

    learning_loop = extract_learning_loop_section(skill_text)
    if repository and skill_text and learning_loop is None:
        result.failures.append("SKILL.md is missing ## Learning Loop")
    elif repository and learning_loop is not None:
        learning_loop = " ".join(learning_loop.split())
        for snippet in LEARNING_LOOP_REQUIRED_SNIPPETS:
            if snippet not in learning_loop:
                result.failures.append(
                    f"## Learning Loop is missing required text: {snippet}"
                )

    if profile == "stateful-workflow" and skill_text:
        validate_stateful_workflow_profile(skill_text, result)

    if repository or require_evals:
        validate_trigger_evals(skill_dir, require_evals=require_evals, result=result)

    for child in sorted(skill_dir.iterdir()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        if repository and child.name not in KNOWN_OPTIONAL_DIRS:
            result.warnings.append(
                f"non-canonical folder reported for review: {child.name}/"
            )

    try:
        refs = referenced_paths(skill_md)
    except (OSError, FormatError) as exc:
        result.failures.append(f"cannot scan local references: {exc}")
        refs = set()

    for ref in sorted(refs):
        try:
            if Path(ref).is_absolute() or any(ord(char) < 32 or ord(char) == 127 for char in ref):
                raise ValueError("invalid path")
            # The lead loop has one canonical owner shared by sibling skills.
            # This exact reference is the only cross-skill exception; all other
            # resources retain their skill-local boundary.
            shared_lead = ref == "../implement/references/lead-workflow.md"
            allowed_root = skill_dir
            if shared_lead:
                allowed_root = skill_dir.parent / "implement"
                owner = allowed_root / "SKILL.md"
                if allowed_root.is_symlink() or owner.is_symlink() or not owner.is_file():
                    raise ValueError("missing shared reference owner")
            candidate = skill_dir
            for part in Path(ref).parts:
                candidate /= part
                if candidate.is_symlink():
                    raise ValueError("symlink component")
            if not candidate.resolve().is_relative_to(allowed_root.resolve()):
                raise ValueError("escaped reference")
            if shared_lead and candidate.exists() and not candidate.is_file():
                raise ValueError("shared reference is not a regular file")
            if not candidate.exists():
                result.failures.append(f"referenced local path does not exist: {ref}")
        except (OSError, RuntimeError, ValueError):
            result.failures.append("referenced local path must be valid and stay inside skill without symlinks")

    if not standard_name(name) or name != skill_dir.name:
        result.standard_fields = "FAIL"
        result.strict_conformity = "FAIL"
    return result


def discover_skills(target: Path) -> tuple[list[Path], list[str]]:
    target = target.expanduser()
    warnings: list[str] = []

    if not target.exists():
        return [], [f"{target}: path does not exist"]
    if not target.is_dir():
        return [], [f"{target}: path is not a directory"]
    if (target / "SKILL.md").exists():
        return [target], warnings

    child_dirs = [
        child
        for child in sorted(target.iterdir())
        if child.is_dir() and not child.name.startswith(".")
    ]
    skills = [child for child in child_dirs if (child / "SKILL.md").exists()]
    missing = [child for child in child_dirs if not (child / "SKILL.md").exists()]

    for child in missing:
        warnings.append(f"{child}: child directory has no SKILL.md")

    if not skills:
        warnings.append(f"{target}: no skill folders found")
    return skills, warnings


def print_result(result: SkillResult) -> None:
    status = "OK" if result.ok else "FAIL"
    print(f"{status} {result.path}")
    print(f"  STANDARD_FIELDS: {result.standard_fields}; STRICT_FRONTMATTER: {result.strict_conformity}")
    if result.extensions:
        print("  HOST_EXTENSIONS: " + ", ".join(result.extensions) + "; strict standard-only consumers may reject this file; runtime behavior unverified")
    for warning in result.warnings:
        print(f"  WARN: {warning}")
    for failure in result.failures:
        print(f"  FAIL: {failure}")


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    all_results: list[SkillResult] = []
    discovery_warnings: list[str] = []

    for target in args.targets:
        skills, warnings = discover_skills(target)
        discovery_warnings.extend(warnings)
        all_results.extend(
            validate_skill(
                skill,
                profile=args.profile,
                agent=args.agent,
                policy=args.policy,
                require_evals=args.require_evals,
            )
            for skill in skills
        )

    for warning in discovery_warnings:
        print(f"WARN: {warning}")

    for result in all_results:
        print_result(result)

    if not all_results:
        print("FAIL: no skills validated")
        return 1

    failures = sum(len(result.failures) for result in all_results)
    warnings = len(discovery_warnings) + sum(
        len(result.warnings) for result in all_results
    )
    print(
        f"Validated {len(all_results)} skill(s): "
        f"{failures} failure(s), {warnings} warning(s)"
    )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
