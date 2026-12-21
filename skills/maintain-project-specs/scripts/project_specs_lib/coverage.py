"""Rebuild the execution-facing index from canonical record text."""
from __future__ import annotations

from pathlib import PurePosixPath
import re


EXTENSIONS = {
    ".md",
    ".txt",
    ".rst",
    ".adoc",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".html",
    ".htm",
    ".pdf",
    ".docx",
    ".csv",
    ".tsv",
    ".xlsx",
    ".pptx",
    ".png",
    ".jpg",
    ".jpeg",
    ".svg",
    ".webp",
}
SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    ".cache",
}
GENERATED = ("docs/contracts/design-extractions", "docs/reports/design-extractions")


def design_source_path(path, source_root):
    """Whether a regular file under the reviewed source directory is a design input."""
    relative = PurePosixPath(path)
    parents = (PurePosixPath(source_root) / relative).parts[:-1]
    return (relative.suffix.lower() in EXTENSIONS and not relative.name.startswith(".env")
            and not SKIP_DIRS.intersection(relative.parts[:-1])
            and not any(tuple(parents[i:i + 3]) in (("docs", "contracts", "design-extractions"),
                                                     ("docs", "reports", "design-extractions"))
                        for i in range(len(parents))))




def markdown_contract(text: str) -> str:
    """Normalize soft wraps in ordinary prose and redundant paragraph separators."""
    lines = []
    fence = None
    continuation_indent = None
    for line in text.replace("\r\n", "\n").split("\n"):
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if marker and fence is None:
            fence = marker[1]
            lines.append(line)
            continuation_indent = None
        elif fence is not None:
            lines.append(line)
            if marker and marker[1].startswith(fence) and not line[marker.end():].strip():
                fence = None
        elif re.fullmatch(r"<!-- markdownlint-disable-next-line MD013 -->", line):
            continue
        elif not line:
            if lines and lines[-1]:
                lines.append("")
            continuation_indent = None
        else:
            # A top-level bullet can continue at its text column or with a
            # lazy unindented soft wrap. Preserve code and structural lines.
            bullet = line.startswith("- ")
            content = line[2:] if bullet else line
            if not bullet and continuation_indent == 2:
                content = content.removeprefix("  ")
            plain = content[:1].isalpha() and not any(c in content for c in "|`<>")
            if plain and not bullet and continuation_indent is not None:
                lines[-1] += " " + content
            else:
                lines.append(line)
            if not plain or line.endswith(("  ", "\\")):
                continuation_indent = None
            elif bullet:
                continuation_indent = 2
            elif continuation_indent is None:
                continuation_indent = 0
    return "\n".join(lines).strip("\n")


def bullet_definitions(text):
    """Yield complete top-level list items, preserving nested examples."""
    item = []
    fence = None
    for line in text.splitlines():
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if fence is not None:
            if item:
                item.append(line.removeprefix("  "))
            if marker and marker[1].startswith(fence) and not line[marker.end():].strip():
                fence = None
            continue
        if marker:
            fence = marker[1]
        if line.startswith("- "):
            if item:
                yield markdown_contract("\n".join(item))
            item = [line[2:]]
        elif item and (not line.strip() or line.startswith("  ")):
            item.append(line.removeprefix("  "))
        elif item and item[-1] and line[:1].isalpha():
            item.append(line)
        elif item:
            yield markdown_contract("\n".join(item))
            item = []
    if item:
        yield markdown_contract("\n".join(item))


def record_index(identifier, block, sections, digest):
    """Return owner-qualified checks, including definitions under continuation headings."""
    criteria = {}
    lines = []
    fence = None
    evidence = False
    for line in block.splitlines(keepends=True):
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if fence is None:
            if line.startswith("#### "):
                evidence = line.strip() in {"#### Implementation Evidence", "#### Verification Evidence"}
            if marker:
                fence = marker[1]
        elif marker and marker[1].startswith(fence) and not line[marker.end():].strip():
            fence = None
        if not evidence:
            lines.append(line)
    contract = "".join(lines)
    label = re.compile(r"((?:AC|NC|TDD)-[0-9]+):\s*")
    for text in bullet_definitions(contract):
        named = label.match(text)
        if named:
            key = named[1]
            pin = digest(text)
            if key in criteria and criteria[key] != pin:
                key += "-" + pin[:12]
            criteria[key] = pin
    for heading, content in sections.items():
        for text in bullet_definitions(content):
            if not label.match(text):
                criteria[digest([heading, text])[:20]] = digest(text)
    return {
        "contract_sha256": digest(markdown_contract(contract)),
        "criteria": {identifier + ":" + key: value for key, value in criteria.items()},
    }


def objective_index(pair, selection=None, *, incomplete=False):
    """Select records or individually authorized checks. None selects all current records."""
    records = {r["id"]: r for kind in ("requirements", "design") for r in pair[kind].get("records", [])}
    obligations = {}
    selected = set(selection or ())
    known = set(records).union(*(r["criteria"] for r in records.values()))
    if selection is not None and (not selected or selected - known and not incomplete):
        raise ValueError("objective selects unavailable canonical records or checks")
    if selection is not None:
        features = [r for r in pair["design"].get("records", []) if r["status"] != "superseded"]
        for req in {key for feat in features if feat["id"] in selected for key in feat["requirements"]}:
            requirement = records.get(req)
            if requirement is None or requirement["status"] == "superseded":
                continue
            covering = {feat["id"] for feat in features if req in feat["requirements"]}
            if covering <= selected:
                selected.add(req)
            elif req not in selected and selected.isdisjoint(requirement["criteria"]):
                raise ValueError(f"select the applicable checks from shared requirement {req} for the whole feature")
    for key, record in records.items():
        if record["status"] == "superseded":
            continue
        entire = selection is None or key in selected
        checks = record["criteria"] if entire else {
            k: v for k, v in record["criteria"].items() if k in selected}
        if entire or checks:
            obligations[key] = {"record": record, "checks": checks, "entire_record": entire}
    return obligations


def readiness_gaps(pair):
    """Map current records to the specification that needs reconciliation."""
    features = pair["design"].get("records", [])
    requirements = {r["id"]: r["status"] for r in pair["requirements"].get("records", [])
                    if r["status"] != "superseded"}
    gaps = {}
    covered = set()
    for feature in features:
        if feature["status"] == "superseded":
            continue
        if feature["status"] != "ready":
            gaps[feature["id"]] = "design"
        elif requirements.keys().isdisjoint(feature["requirements"]) and pair["requirements"].get("managed"):
            gaps[feature["id"]] = "requirements"
        else:
            covered.update(feature["requirements"])
    for key, status in requirements.items():
        if status in {"draft", "blocked"}:
            gaps[key] = "requirements"
        elif key not in covered:
            gaps[key] = "design"
    return gaps
