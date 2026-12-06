"""Pure bounded Markdown review facts; no I/O, lifecycle or semantic authority."""

from __future__ import annotations

import hashlib
import re
from copy import deepcopy
from datetime import datetime

from ai_support.contracts import canonical_json

PROFILE = "aep-markdown-review-v1"
MAX_DOCUMENT = 1048576
MAX_SAFE = 9007199254740991
SCOPE = ("tenant_id", "application_project_id", "cloud_workspace_id")
PROPOSAL = {*SCOPE, "specification_id", "revision", "digest"}
COMMAND = {
    "expected_revision",
    "digest",
    "preview_digest",
    "dispositions",
    "questions",
    "external_normative_dependencies",
    "review_statement",
}
REVIEW = {"dispositions", "questions", "external_normative_dependencies", "review_statement"}
ID = r"(?:REQ|FEAT|AC)-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*"
OPEN = re.compile(r"^ {0,3}<!-- (REQUIREMENT|FEATURE): (\S+) (.+) --> *$")
CLOSE = re.compile(r"^ {0,3}<!-- /(REQUIREMENT|FEATURE): (\S+) --> *$")
MARKER = re.compile(r"^[ \t]*<!--[ \t]*/?(?:REQUIREMENT|FEATURE)\b", re.I)
HEADING = re.compile(r"^ {0,3}(#{1,6}) +(.+?) *$")
BULLET = re.compile(r"^ {0,3}(?:[-+*]|[0-9]+[.)]) +")
AC_LOOK = re.compile(r"^[ \t]*(?:(?:[-+*]|[0-9]+[.)])[ \t]+)?AC-[^\r\n]*:")
AC = re.compile(r"^ {0,3}[-+*] +(AC-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*): (.+?) *$")
SECTIONS = {
    "Acceptance Criteria": "acceptance_criteria",
    "Selected Option": "selected_option",
    "Alternatives Considered": "alternatives_considered",
}


class InputError(ValueError):
    """Invalid document bytes, immutable inputs, command, anchor or review graph."""


class LimitError(InputError):
    """A declared bound was exceeded; the caller must reject rather than truncate."""


def _hash(raw):
    return hashlib.sha256(raw).hexdigest()


def _closed(value, keys):
    if type(value) is not dict or set(value) != set(keys):
        raise InputError("Invalid closed object")
    return value


def _text(value, maximum=2048, *, nonempty=True):
    if type(value) is not str or "\x00" in value:
        raise InputError("Invalid text")
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError as exc:
        raise InputError("Invalid Unicode text") from exc
    if len(value) > maximum:
        raise LimitError("Text limit exceeded")
    if nonempty and not value.strip():
        raise InputError("Empty text")
    return value


def _integer(value, minimum=0, maximum=MAX_SAFE):
    if type(value) is not int or not minimum <= value <= maximum:
        raise InputError("Invalid safe integer")
    return value


def _digest(value):
    if type(value) is not str or re.fullmatch(r"[a-f0-9]{64}", value) is None:
        raise InputError("Invalid digest")
    return value


def _list(value, maximum):
    if type(value) is not list:
        raise InputError("Invalid array")
    if len(value) > maximum:
        raise LimitError("Array limit exceeded")
    return value


def _identifier(value, prefix):
    return (
        type(value) is str
        and len(value) <= 128
        and re.fullmatch(ID, value) is not None
        and value.startswith(prefix + "-")
    )


class _Document:
    def __init__(self, name, raw):
        if type(raw) is not bytes:
            raise InputError("Documents must be immutable bytes")
        if len(raw) > MAX_DOCUMENT:
            raise LimitError("Document byte limit exceeded")
        try:
            raw.decode("utf-8", errors="strict")
        except UnicodeError as exc:
            raise InputError("Document is not UTF-8") from exc
        if b"\x00" in raw:
            raise InputError("Document contains NUL")
        self.name, self.raw, self.digest = name, raw, _hash(raw)

    def anchor(self, start, end):
        _integer(start)
        _integer(end)
        if not 0 <= start < end <= len(self.raw):
            raise InputError("Invalid anchor bounds")
        for offset in (start, end):
            if offset < len(self.raw) and self.raw[offset] & 0xC0 == 0x80:
                raise InputError("Anchor is not a UTF-8 boundary")
        return {
            "document": self.name,
            "start_byte": start,
            "end_byte": end,
            "source_digest": self.digest,
            "sha256": _hash(self.raw[start:end]),
        }


def _attributes(kind, identity, text):
    expected = (
        {"status", "priority", "type"}
        if kind == "REQUIREMENT"
        else {"reqs", "status", "delivery", "priority", "version"}
    )
    if not _identifier(identity, "REQ" if kind == "REQUIREMENT" else "FEAT"):
        raise InputError("Invalid marker identity")
    attrs = {}
    for match in re.finditer(r"[^ ]+", text):
        token = match.group()
        if token.count("=") != 1:
            raise InputError("Invalid marker attribute")
        key, value = token.split("=")
        if key in attrs or key not in expected:
            raise InputError("Invalid marker attribute")
        attrs[key] = value
    if set(attrs) != expected:
        raise InputError("Missing marker attribute")
    for key, value in attrs.items():
        if key not in {"reqs", "version"} and re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", value) is None:
            raise InputError("Invalid marker attribute value")
    if kind == "FEATURE":
        if attrs["reqs"].count(",") >= 100:
            raise LimitError("Requirement reference limit exceeded")
        refs = attrs["reqs"].split(",")
        if len(refs) != len(set(refs)) or not all(_identifier(item, "REQ") for item in refs):
            raise InputError("Invalid requirement references")
        if (
            re.fullmatch(r"[1-9][0-9]{0,15}", attrs["version"]) is None
            or int(attrs["version"]) > MAX_SAFE
        ):
            raise InputError("Invalid feature version")
        return {**attrs, "version": int(attrs["version"]), "reqs": refs}
    return attrs


def _lines(document, blockers):
    """Yield physical lines without retaining a document-sized line graph."""
    fence = None
    for match in re.finditer(rb"[^\r\n]*(?:\r\n|\r|\n|$)", document.raw):
        if match.start() == match.end():
            continue
        text = match.group().rstrip(b"\r\n").decode("utf-8")
        visible, delimiter = fence is None, False
        if fence is not None:
            char, length = fence
            if re.fullmatch(r" {0,3}" + re.escape(char) + "{" + str(length) + r",} *", text):
                fence, delimiter = None, True
        else:
            opened = re.fullmatch(r" {0,3}(`{3,}|~{3,})(.*)", text)
            if opened and (opened[1][0] != "`" or "`" not in opened[2]):
                fence, visible, delimiter = (opened[1][0], len(opened[1])), False, True
        yield match.start(), match.end(), text, visible, delimiter
    if fence is not None:
        blockers.add("SPECIFICATION_FENCE_UNCLOSED")


def _parse_document(document, inventory, excerpts, blockers):
    current: dict | None = None
    section = acceptance = None

    def end_acceptance(end):
        nonlocal acceptance
        if acceptance is None:
            return
        assert current is not None
        if len(inventory["acceptance_criteria"]) >= 512:
            raise LimitError("Extracted inventory limit exceeded")
        identity, start, line_end, text = acceptance
        inventory["acceptance_criteria"].append(
            {
                "acceptance_id": identity,
                "requirement_id": current["identity"],
                "anchor": document.anchor(start, end),
            }
        )
        current["acceptance_ids"].append(identity)
        if len(text) < 256:
            # Only display excerpts may truncate; identity hashes the complete span.
            continuation = document.raw[line_end : min(end, line_end + 1024)].decode(
                "utf-8", errors="ignore"
            )
            text += "\n" + continuation
        excerpts["acceptance_criteria"].append(
            {"acceptance_id": identity, "text_excerpt": text.strip()[:256]}
        )
        acceptance = None

    def end_section(end):
        nonlocal section
        if section is not None:
            assert current is not None
            # A duplicate section is invalid, not an unbounded second inventory.
            if not any(row["kind"] == section["kind"] for row in current["sections"]):
                current["sections"].append(
                    {
                        "kind": section["kind"],
                        "anchor": document.anchor(section["start"], end),
                        "nonempty": section["nonempty"],
                    }
                )
            section = None

    def end_block(end, content_end):
        nonlocal current
        assert current is not None
        key = "requirements" if current["kind"] == "REQUIREMENT" else "features"
        if len(inventory[key]) >= 100:
            raise LimitError("Extracted inventory limit exceeded")
        end_acceptance(content_end)
        end_section(content_end)
        title = current["title"]
        if current["heading_count"] != 1 or not title or len(title) > 256:
            blockers.add("SPECIFICATION_HEADING_INVALID")
        attrs, identity = current["attributes"], current["identity"]
        row = {
            "attributes": {k: v for k, v in attrs.items() if k != "reqs"},
            "anchor": document.anchor(current["start"], end),
            "sections": current["sections"],
        }
        if current["kind"] == "REQUIREMENT":
            key = "requirements"
            row.update(requirement_id=identity, acceptance_ids=current["acceptance_ids"])
            excerpt = {"requirement_id": identity, "title_excerpt": (title or "")[:256]}
        else:
            key = "features"
            row.update(feature_id=identity, requirement_ids=attrs["reqs"])
            excerpt = {"feature_id": identity, "title_excerpt": (title or "")[:256]}
        inventory[key].append(row)
        excerpts[key].append(excerpt)
        current = None

    for start, end, text, visible, delimiter in _lines(document, blockers):
        if not visible:
            if section is not None and not delimiter and text.strip():
                section["nonempty"] = True
            continue
        opening, closing = OPEN.fullmatch(text), CLOSE.fullmatch(text)
        if opening:
            try:
                attrs = _attributes(opening[1], opening[2], opening[3])
            except LimitError:
                raise
            except InputError:
                blockers.add("SPECIFICATION_MARKER_INVALID")
                continue
            if current is not None:
                blockers.add("SPECIFICATION_BLOCK_INVALID")
                continue
            if (document.name == "requirements") != (opening[1] == "REQUIREMENT"):
                blockers.add("SPECIFICATION_BLOCK_INVALID")
            current = {
                "kind": opening[1],
                "identity": opening[2],
                "attributes": attrs,
                "start": start,
                "title": None,
                "heading_count": 0,
                "sections": [],
                "acceptance_ids": [],
            }
            continue
        if closing:
            if current is None or (closing[1], closing[2]) != (
                current["kind"],
                current["identity"],
            ):
                blockers.add("SPECIFICATION_BLOCK_INVALID")
            else:
                end_block(end, start)
            continue
        if MARKER.match(text):
            blockers.add("SPECIFICATION_MARKER_INVALID")
            continue
        heading = HEADING.fullmatch(text)
        if acceptance is not None and (heading or BULLET.match(text)):
            end_acceptance(start)
        if heading:
            end_section(start)
            if current is not None:
                identity = current["identity"]
                if len(heading[1]) == 3 and heading[2].startswith(identity + ": "):
                    current["heading_count"] += 1
                    current["title"] = heading[2][len(identity) + 2 :].strip()
                kind = SECTIONS.get(heading[2]) if len(heading[1]) == 4 else None
                allowed = (
                    {"acceptance_criteria"}
                    if current["kind"] == "REQUIREMENT"
                    else {"selected_option", "alternatives_considered"}
                )
                if kind in allowed:
                    if any(row["kind"] == kind for row in current["sections"]):
                        blockers.add("SPECIFICATION_SECTION_DUPLICATE")
                    section = {"kind": kind, "start": start, "nonempty": False}
            continue
        if AC_LOOK.match(text):
            match = AC.fullmatch(text)
            under_ac = (
                current is not None
                and current["kind"] == "REQUIREMENT"
                and section is not None
                and section["kind"] == "acceptance_criteria"
            )
            if (
                match is None
                or not _identifier(match[1], "AC")
                or not match[2].strip()
                or not under_ac
            ):
                blockers.add("SPECIFICATION_AC_INVALID")
            else:
                acceptance = (match[1], start, end, match[2])
        if section is not None and text.strip():
            section["nonempty"] = True
    if current is not None:
        blockers.add("SPECIFICATION_BLOCK_INVALID")
        end_block(len(document.raw), len(document.raw))


def _extract(documents):
    inventory: dict[str, list[dict]] = {
        "requirements": [],
        "features": [],
        "acceptance_criteria": [],
    }
    excerpts: dict[str, list[dict]] = {key: [] for key in inventory}
    blockers: set[str] = set()
    for document in documents.values():
        _parse_document(document, inventory, excerpts, blockers)
    for key, field in (
        ("requirements", "requirement_id"),
        ("features", "feature_id"),
        ("acceptance_criteria", "acceptance_id"),
    ):
        ids = [row[field] for row in inventory[key]]
        if len(ids) != len(set(ids)):
            blockers.add("SPECIFICATION_ID_DUPLICATE")
    requirement_ids = {row["requirement_id"] for row in inventory["requirements"]}
    if not requirement_ids:
        blockers.add("SPECIFICATION_REQUIREMENTS_EMPTY")
    if any(
        ref not in requirement_ids
        for row in inventory["features"]
        for ref in row["requirement_ids"]
    ):
        blockers.add("SPECIFICATION_FEATURE_REFERENCE_INVALID")
    return inventory, excerpts, sorted(blockers)


def _proposal(value):
    _closed(value, PROPOSAL)
    for key in (*SCOPE, "specification_id"):
        _text(value[key], 512)
    _integer(value["revision"], 1)
    _digest(value["digest"])
    return deepcopy(value)


def _sources(proposal, source, documents):
    _closed(
        source,
        {
            *SCOPE,
            "source_revision_id",
            "source_manifest_digest",
            "requirements",
            "design",
            "acceptance_ids",
        },
    )
    for key in (*SCOPE, "source_revision_id"):
        _text(source[key], 512)
    _digest(source["source_manifest_digest"])
    if any(proposal[key] != source[key] for key in SCOPE):
        raise InputError("Source scope mismatch")
    for name, document in documents.items():
        pin = _closed(source[name], {"file_id", "artifact_id", "sha256"})
        _text(pin["file_id"], 512)
        _text(pin["artifact_id"], 512)
        if _digest(pin["sha256"]) != document.digest:
            raise InputError("Document pin mismatch")
    selected = _list(source["acceptance_ids"], 100)
    if not selected:
        raise InputError("A proposal requires selected acceptance identities")
    for identity in selected:
        _text(identity, 512)
    if len(selected) != len(set(selected)):
        raise InputError("Duplicate selected acceptance identity")
    if _hash(canonical_json(source)) != proposal["digest"]:
        raise InputError("Proposal semantic digest mismatch")
    return deepcopy(source)


def build_preview(proposal, source, requirements_bytes, design_bytes):
    """Return detached preview and its exact canonical identity bytes."""
    documents = {
        "requirements": _Document("requirements", requirements_bytes),
        "design": _Document("design", design_bytes),
    }
    proposal = _proposal(proposal)
    source = _sources(proposal, source, documents)
    inventory, excerpts, blockers = _extract(documents)
    identity = {
        "profile": PROFILE,
        "proposal": proposal,
        "source": source,
        "inventory": inventory,
        "machine_blocking_codes": blockers,
    }
    raw = canonical_json(identity)
    result = {**identity, "preview_digest": _hash(raw), "excerpts": excerpts}
    if len(canonical_json(result)) > MAX_DOCUMENT:
        raise LimitError("Preview response byte limit exceeded")
    return result, raw


def _command_bytes(value):
    try:
        raw = canonical_json(value)
    except (ValueError, RecursionError) as exc:
        raise InputError("Invalid canonical command") from exc
    if len(raw) > 65536:
        raise LimitError("Review command byte limit exceeded")


def validate_review(command, preview, requirements_bytes, design_bytes):
    """Validate one final review and derive blockers from the original document pair."""
    _closed(command, COMMAND)
    _command_bytes(command)
    try:
        fresh, raw = build_preview(
            preview["proposal"], preview["source"], requirements_bytes, design_bytes
        )
        provided = {
            key: preview[key]
            for key in ("profile", "proposal", "source", "inventory", "machine_blocking_codes")
        }
        if canonical_json(provided) != raw or preview["preview_digest"] != fresh["preview_digest"]:
            raise InputError("Preview identity mismatch")
    except (KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, InputError):
            raise
        raise InputError("Invalid preview") from exc
    if (
        _integer(command["expected_revision"], 1) != fresh["proposal"]["revision"]
        or _digest(command["digest"]) != fresh["proposal"]["digest"]
        or _digest(command["preview_digest"]) != fresh["preview_digest"]
    ):
        raise InputError("Review guard mismatch")
    documents = {
        "requirements": _Document("requirements", requirements_bytes),
        "design": _Document("design", design_bytes),
    }
    anchor_count = 0

    def anchors(values):
        nonlocal anchor_count
        _list(values, 64)
        if not values:
            raise InputError("Anchors must be nonempty")
        anchor_count += len(values)
        if anchor_count > 64:
            raise LimitError("Total anchor limit exceeded")
        result = []
        for value in values:
            _closed(value, {"document", "start_byte", "end_byte"})
            if type(value["document"]) is not str or value["document"] not in documents:
                raise InputError("Invalid anchor document")
            result.append(
                documents[value["document"]].anchor(value["start_byte"], value["end_byte"])
            )
        return result

    def narrative(value):
        _closed(value, {"text", "anchors"})
        return {"text": _text(value["text"]), "anchors": anchors(value["anchors"])}

    dispositions = []
    requirement_ids = {row["requirement_id"] for row in fresh["inventory"]["requirements"]}
    seen = set()
    for value in _list(command["dispositions"], 100):
        _closed(
            value, {"requirement_id", "disposition", "rationale", "replacement_requirement_ids"}
        )
        identity = _text(value["requirement_id"], 128)
        if identity not in requirement_ids or identity in seen:
            raise InputError("Disposition identity mismatch")
        seen.add(identity)
        state = value["disposition"]
        if type(state) is not str or state not in {
            "included",
            "deferred",
            "rejected",
            "superseded",
        }:
            raise InputError("Invalid disposition")
        replacements = _list(value["replacement_requirement_ids"], 100)
        for replacement in replacements:
            _text(replacement, 128)
        if len(replacements) != len(set(replacements)) or any(
            item not in requirement_ids or item == identity for item in replacements
        ):
            raise InputError("Invalid supersession reference")
        rationale = value["rationale"]
        if state == "included":
            if rationale is not None:
                raise InputError("Included disposition has no rationale field value")
        else:
            _text(rationale)
        if (state == "superseded") != bool(replacements):
            raise InputError("Invalid replacement list")
        dispositions.append(
            {
                "requirement_id": identity,
                "disposition": state,
                "rationale": rationale,
                "replacement_requirement_ids": list(replacements),
            }
        )
    if seen != requirement_ids:
        raise InputError("Every extracted requirement requires one disposition")
    by_id = {row["requirement_id"]: row for row in dispositions}
    done, visiting = set(), set()

    def terminal(identity):
        if identity in done:
            return
        if identity in visiting:
            raise InputError("Cyclic supersession")
        value = by_id[identity]
        if value["disposition"] == "included":
            done.add(identity)
            return
        if value["disposition"] != "superseded":
            raise InputError("Supersession must terminate in included requirements")
        visiting.add(identity)
        for replacement in value["replacement_requirement_ids"]:
            terminal(replacement)
        visiting.remove(identity)
        done.add(identity)

    for value in dispositions:
        if value["disposition"] == "superseded":
            terminal(value["requirement_id"])
    questions, dependencies = [], []
    question_ids = set()
    raw_questions = _list(command["questions"], 64)
    raw_dependencies = _list(command["external_normative_dependencies"], 64)
    if len(raw_questions) + len(raw_dependencies) > 64:
        raise LimitError("Question and dependency limit exceeded")
    for value in raw_questions:
        _closed(value, {"question_id", "text", "anchors", "answer"})
        identity = _text(value["question_id"], 128)
        if (
            re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", identity) is None
            or identity in question_ids
        ):
            raise InputError("Invalid question identity")
        question_ids.add(identity)
        questions.append(
            {
                "question_id": identity,
                "text": _text(value["text"]),
                "anchors": anchors(value["anchors"]),
                "answer": None if value["answer"] is None else narrative(value["answer"]),
            }
        )
    for value in raw_dependencies:
        _closed(value, {"description", "anchors"})
        dependencies.append(
            {"description": _text(value["description"]), "anchors": anchors(value["anchors"])}
        )
    review = {
        "dispositions": dispositions,
        "questions": questions,
        "external_normative_dependencies": dependencies,
        "review_statement": narrative(command["review_statement"]),
    }
    blockers = set(fresh["machine_blocking_codes"])
    included = {row["requirement_id"] for row in dispositions if row["disposition"] == "included"}
    features = fresh["inventory"]["features"]
    for row in fresh["inventory"]["requirements"]:
        if row["requirement_id"] not in included:
            continue
        if not row["acceptance_ids"] or not any(
            row["requirement_id"] in feature["requirement_ids"] for feature in features
        ):
            blockers.add("SPECIFICATION_REQUIREMENT_UNCOVERED")
    for feature in features:
        if included.intersection(feature["requirement_ids"]):
            present = {section["kind"] for section in feature["sections"] if section["nonempty"]}
            if not {"selected_option", "alternatives_considered"} <= present:
                blockers.add("SPECIFICATION_DESIGN_SECTION_MISSING")
    required_acs = {
        row["acceptance_id"]
        for row in fresh["inventory"]["acceptance_criteria"]
        if row["requirement_id"] in included
    }
    if set(fresh["source"]["acceptance_ids"]) != required_acs or len(required_acs) > 100:
        blockers.add("SPECIFICATION_ACCEPTANCE_COVERAGE_INCOMPLETE")
    if any(question["answer"] is None for question in questions):
        blockers.add("SPECIFICATION_QUESTION_UNRESOLVED")
    if dependencies:
        blockers.add("SPECIFICATION_EXTERNAL_NORMATIVE_DEPENDENCY")
    return review, sorted(blockers)


def _canonical_value(value, depth=0):
    if depth > 16:
        raise InputError("Canonical identity nesting limit exceeded")
    if value is None or type(value) is bool:
        return
    if type(value) is int:
        _integer(value, -MAX_SAFE)
    elif type(value) is str:
        _text(value, MAX_DOCUMENT, nonempty=False)
    elif type(value) is list:
        for child in value:
            _canonical_value(child, depth + 1)
    elif type(value) is dict:
        for key, child in value.items():
            _text(key, 128)
            _canonical_value(child, depth + 1)
    else:
        raise InputError("Canonical identities do not allow floats or coercion")


def assessment_identity(
    assessment_id, proposal, preview_digest, review, blocking_codes, reviewer, created_at
):
    """Bind a previously validated review to explicit server identities and time.

    This function creates no assessment, checks no permissions and confers no readiness.
    """
    _text(assessment_id, 512)
    proposal = _proposal(proposal)
    _digest(preview_digest)
    _closed(review, REVIEW)
    _closed(reviewer, {"tenant_id", "principal_id"})
    _text(reviewer["tenant_id"], 512)
    _text(reviewer["principal_id"], 512)
    if reviewer["tenant_id"] != proposal["tenant_id"]:
        raise InputError("Reviewer tenant mismatch")
    _text(created_at, 27)
    if (
        re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z", created_at
        )
        is None
    ):
        raise InputError("Assessment time requires UTC microseconds")
    try:
        datetime.strptime(created_at, "%Y-%m-%dT%H:%M:%S.%fZ")
    except ValueError as exc:
        raise InputError("Invalid assessment calendar time") from exc
    _list(blocking_codes, 64)
    for code in blocking_codes:
        _text(code, 128)
    if blocking_codes != sorted(set(blocking_codes)):
        raise InputError("Blockers must be unique and sorted")
    identity = {
        "profile": PROFILE,
        "assessment_id": assessment_id,
        "proposal": proposal,
        "preview_digest": preview_digest,
        "review": deepcopy(review),
        "blocking_codes": list(blocking_codes),
        "reviewer": deepcopy(reviewer),
        "created_at": created_at,
    }
    _canonical_value(identity)
    raw = canonical_json(identity)
    return identity, raw, _hash(raw)
