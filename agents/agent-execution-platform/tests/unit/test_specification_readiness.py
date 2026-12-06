"""Pure readiness facts bind original bytes, never author execution or delivery."""

import hashlib

import pytest

from ai_support.cloud_workspaces.specification_readiness import (
    PROFILE,
    InputError,
    LimitError,
    assessment_identity,
    build_preview,
    validate_review,
)
from ai_support.contracts import canonical_json

REQUIREMENTS = b"""<!-- REQUIREMENT: REQ-A status=active priority=P0 type=feature -->
### REQ-A: A requirement
#### Acceptance Criteria
- AC-A: Observe the declared result.
<!-- /REQUIREMENT: REQ-A -->
"""
DESIGN = b"""<!-- FEATURE: FEAT-A reqs=REQ-A status=ready delivery=complete priority=P0 version=1 -->
### FEAT-A: A design
#### Selected Option
Use the existing owner.
#### Alternatives Considered
Another approach needs more state.
<!-- /FEATURE: FEAT-A -->
"""


def inputs(requirements=REQUIREMENTS, design=DESIGN, acceptance_ids=None):
    source = {
        "tenant_id": "tenant",
        "application_project_id": "project",
        "cloud_workspace_id": "workspace",
        "source_revision_id": "source",
        "source_manifest_digest": "a" * 64,
        "requirements": {
            "file_id": "requirements",
            "artifact_id": "requirements-artifact",
            "sha256": hashlib.sha256(requirements).hexdigest(),
        },
        "design": {
            "file_id": "design",
            "artifact_id": "design-artifact",
            "sha256": hashlib.sha256(design).hexdigest(),
        },
        "acceptance_ids": ["AC-A"] if acceptance_ids is None else acceptance_ids,
    }
    proposal = {
        key: source[key] for key in ("tenant_id", "application_project_id", "cloud_workspace_id")
    }
    proposal.update(
        specification_id="proposal",
        revision=1,
        digest=hashlib.sha256(canonical_json(source)).hexdigest(),
    )
    return proposal, source


def preview(requirements=REQUIREMENTS, design=DESIGN, acceptance_ids=None):
    proposal, source = inputs(requirements, design, acceptance_ids)
    return build_preview(proposal, source, requirements, design)


def command(value, **changes):
    return {
        "expected_revision": value["proposal"]["revision"],
        "digest": value["proposal"]["digest"],
        "preview_digest": value["preview_digest"],
        "dispositions": [
            {
                "requirement_id": "REQ-A",
                "disposition": "included",
                "rationale": None,
                "replacement_requirement_ids": [],
            }
        ],
        "questions": [],
        "external_normative_dependencies": [],
        "review_statement": {
            "text": "I reviewed included scope, completeness, decisions, assumptions and self-contained acceptance definitions.",
            "anchors": [
                {"document": "requirements", "start_byte": 0, "end_byte": len(REQUIREMENTS)}
            ],
        },
        **changes,
    }


def test_complete_profile_is_reviewable_but_authored_delivery_is_not_authority():
    value, raw = preview()
    assert value["profile"] == PROFILE == "aep-markdown-review-v1"
    assert value["machine_blocking_codes"] == []
    assert value["inventory"]["requirements"][0]["acceptance_ids"] == ["AC-A"]
    assert value["inventory"]["features"][0]["requirement_ids"] == ["REQ-A"]
    review, blockers = validate_review(command(value), value, REQUIREMENTS, DESIGN)
    assert blockers == []
    assert set(review) == {
        "dispositions",
        "questions",
        "external_normative_dependencies",
        "review_statement",
    }
    assert hashlib.sha256(raw).hexdigest() == value["preview_digest"]
    assert raw == canonical_json(
        {
            key: value[key]
            for key in ("profile", "proposal", "source", "inventory", "machine_blocking_codes")
        }
    )
    assert not {"ready", "state", "delivery", "reviewer"}.intersection(value)


def test_assessment_identity_uses_only_explicit_server_fields_and_complete_review():
    value, _ = preview()
    review, blockers = validate_review(command(value), value, REQUIREMENTS, DESIGN)
    semantic, raw, digest = assessment_identity(
        "assessment",
        value["proposal"],
        value["preview_digest"],
        review,
        blockers,
        {"tenant_id": "tenant", "principal_id": "reviewer"},
        "2026-12-04T00:00:00.000001Z",
    )
    assert set(semantic) == {
        "profile",
        "assessment_id",
        "proposal",
        "preview_digest",
        "review",
        "blocking_codes",
        "reviewer",
        "created_at",
    }
    assert raw == canonical_json(semantic) and digest == hashlib.sha256(raw).hexdigest()


@pytest.mark.parametrize(
    "start,end", [(True, 1), (0, False), (-1, 1), (1, 1), (2, 1), (0, len(REQUIREMENTS) + 1)]
)
def test_anchor_requires_exact_safe_integer_offsets(start, end):
    value, _ = preview()
    supplied = command(value)
    supplied["review_statement"]["anchors"][0].update(start_byte=start, end_byte=end)
    with pytest.raises(InputError):
        validate_review(supplied, value, REQUIREMENTS, DESIGN)


def test_document_limit_is_rejected_without_partial_inventory():
    with pytest.raises(LimitError):
        preview(b"x" * (1048576 + 1))


def review_for(value, requirements=REQUIREMENTS, design=DESIGN, **changes):
    supplied = command(value)
    supplied["dispositions"] = [
        {
            "requirement_id": row["requirement_id"],
            "disposition": "included",
            "rationale": None,
            "replacement_requirement_ids": [],
        }
        for row in value["inventory"]["requirements"]
    ]
    supplied["review_statement"]["anchors"] = [
        {"document": "requirements", "start_byte": 0, "end_byte": len(requirements)}
    ]
    supplied.update(changes)
    return validate_review(supplied, value, requirements, design)


def named_pair(count):
    requirements = b"".join(
        REQUIREMENTS.replace(b"REQ-A", f"REQ-{i}".encode()).replace(b"AC-A", f"AC-{i}".encode())
        for i in range(count)
    )
    design = b"".join(
        DESIGN.replace(b"FEAT-A", f"FEAT-{i}".encode()).replace(b"REQ-A", f"REQ-{i}".encode())
        for i in range(count)
    )
    return requirements, design, [f"AC-{i}" for i in range(count)]


@pytest.mark.parametrize("ending", [b"\n", b"\r\n", b"\r"])
def test_inventory_spans_are_exact_original_utf8_bytes_and_line_endings(ending):
    requirements = REQUIREMENTS.replace(b"A requirement", "A 💡 requirement".encode()).replace(
        b"\n", ending
    )
    design = DESIGN.replace(b"\n", ending)
    value, raw = preview(requirements, design)
    assert value["machine_blocking_codes"] == []
    assert value["excerpts"]["requirements"][0]["title_excerpt"] == "A 💡 requirement"
    documents = {"requirements": requirements, "design": design}
    for rows in value["inventory"].values():
        for row in rows:
            for anchor in [
                row["anchor"],
                *(section["anchor"] for section in row.get("sections", [])),
            ]:
                content = documents[anchor["document"]]
                selected = content[anchor["start_byte"] : anchor["end_byte"]]
                selected.decode("utf-8")
                assert anchor["source_digest"] == hashlib.sha256(content).hexdigest()
                assert anchor["sha256"] == hashlib.sha256(selected).hexdigest()
    review, blockers = review_for(value, requirements, design)
    assert (
        blockers == []
        and review["review_statement"]["anchors"][0]["sha256"]
        == hashlib.sha256(requirements).hexdigest()
    )
    assert hashlib.sha256(raw).hexdigest() == value["preview_digest"]


def test_human_anchor_cannot_split_utf8_code_point():
    requirements = REQUIREMENTS.replace(b"A requirement", "💡 title".encode())
    value, _ = preview(requirements)
    start = requirements.index("💡".encode())
    supplied = command(value)
    supplied["review_statement"]["anchors"] = [
        {"document": "requirements", "start_byte": start, "end_byte": start + 4}
    ]
    review, _ = validate_review(supplied, value, requirements, DESIGN)
    assert (
        review["review_statement"]["anchors"][0]["sha256"]
        == hashlib.sha256("💡".encode()).hexdigest()
    )
    for first, last in [(start + 1, start + 4), (start, start + 3)]:
        supplied["review_statement"]["anchors"][0].update(start_byte=first, end_byte=last)
        with pytest.raises(InputError):
            validate_review(supplied, value, requirements, DESIGN)


@pytest.mark.parametrize(
    "raw",
    [
        b"\xff",
        b"\xed\xa0\x80",
        b"\xf0\x9f",
        b"a\x00b",
        bytearray(REQUIREMENTS),
        REQUIREMENTS.decode(),
    ],
)
def test_invalid_or_mutable_document_input_is_rejected(raw):
    proposal, source = inputs()
    with pytest.raises(InputError):
        build_preview(proposal, source, raw, DESIGN)


@pytest.mark.parametrize("marker", [b"```python", b"~~~~ text", b"   `````"])
def test_fences_hide_markers_headings_and_acceptance_definitions(marker):
    fence = marker.lstrip().split(b" ")[0].split(b"python")[0]
    hidden = b"\n".join(
        [
            marker,
            REQUIREMENTS,
            b"#### Acceptance Criteria",
            b"- AC-HIDDEN: Ignore this.",
            fence,
            b"",
        ]
    )
    value, _ = preview(hidden + REQUIREMENTS)
    assert value["machine_blocking_codes"] == []
    assert (
        len(value["inventory"]["requirements"])
        == len(value["inventory"]["acceptance_criteria"])
        == 1
    )
    assert value["inventory"]["requirements"][0]["anchor"]["start_byte"] == len(hidden)


def test_short_or_wrong_fence_closer_and_nested_openings_do_not_end_fence():
    prefix = b"```` language\n~~~\n```\n" + REQUIREMENTS + b"````   \n"
    value, _ = preview(prefix + REQUIREMENTS)
    assert value["machine_blocking_codes"] == []
    assert value["inventory"]["requirements"][0]["anchor"]["start_byte"] == len(prefix)
    blocked, _ = preview(b"~~~\n" + REQUIREMENTS)
    assert "SPECIFICATION_FENCE_UNCLOSED" in blocked["machine_blocking_codes"]


def test_backtick_info_with_backtick_is_not_an_opening_fence():
    value, _ = preview(b"``` invalid`info\n" + REQUIREMENTS)
    assert value["machine_blocking_codes"] == []
    assert len(value["inventory"]["requirements"]) == 1


@pytest.mark.parametrize(
    "before,after",
    [
        (b"status=active", b"status=active unknown=value"),
        (b"status=active", b"status=active status=active"),
        (b" status=active", b""),
        (b"status=active", b"status="),
        (b"status=active", "status=💡".encode()),
        (b"REQ-A", b"REQ-A--B"),
        (b"REQ-A", b"REQ-" + b"A" * 125),
        (b"<!-- REQUIREMENT:", b"    <!-- REQUIREMENT:"),
        (b"<!-- REQUIREMENT:", b"\t<!-- REQUIREMENT:"),
        (b"<!-- REQUIREMENT:", b"<!-- requirement:"),
    ],
)
def test_malformed_requirement_prefixes_block_instead_of_disappearing(before, after):
    value, _ = preview(REQUIREMENTS.replace(before, after, 1))
    assert value["machine_blocking_codes"]


@pytest.mark.parametrize(
    "version", ["0", "01", "+1", "1.0", "1e2", "9007199254740992", "999999999999999999999999"]
)
def test_feature_version_is_canonical_safe_positive_decimal(version):
    value, _ = preview(design=DESIGN.replace(b"version=1", b"version=" + version.encode()))
    assert "SPECIFICATION_MARKER_INVALID" in value["machine_blocking_codes"]


def test_maximum_feature_version_and_unordered_attributes_are_valid():
    requirements = REQUIREMENTS.replace(
        b"status=active priority=P0 type=feature", b"type=feature priority=P0 status=active"
    )
    design = DESIGN.replace(b"version=1", b"version=9007199254740991")
    value, _ = preview(requirements, design)
    assert value["machine_blocking_codes"] == []
    assert value["inventory"]["features"][0]["attributes"]["version"] == 9007199254740991


@pytest.mark.parametrize(
    "references", ["REQ-A,REQ-A", "REQ-A, REQ-B", "", "REQ-A,,REQ-B", "REQ-UNKNOWN"]
)
def test_requirement_references_are_unique_typed_and_resolved(references):
    value, _ = preview(design=DESIGN.replace(b"reqs=REQ-A", b"reqs=" + references.encode()))
    assert value["machine_blocking_codes"]


@pytest.mark.parametrize(
    "requirements",
    [
        REQUIREMENTS.replace(b"<!-- /REQUIREMENT: REQ-A -->", b""),
        REQUIREMENTS.replace(b"<!-- /REQUIREMENT: REQ-A -->", b"<!-- /REQUIREMENT: REQ-B -->"),
        REQUIREMENTS.replace(b"### REQ-A:", b"### REQ-B:"),
        REQUIREMENTS.replace(
            b"### REQ-A: A requirement", b"### REQ-A: A requirement\n### REQ-A: Repeated"
        ),
        REQUIREMENTS.replace(b"### REQ-A: A requirement", b"### REQ-A: "),
        REQUIREMENTS.replace(b"### REQ-A: A requirement", b"### REQ-A: " + b"x" * 257),
        REQUIREMENTS.replace(
            b"### REQ-A:",
            b"<!-- REQUIREMENT: REQ-B status=active priority=P0 type=feature -->\n### REQ-A:",
        ),
    ],
)
def test_unclosed_nested_mismatched_blocks_and_heading_errors_block(requirements):
    value, _ = preview(requirements)
    assert value["machine_blocking_codes"]


def test_title_scalar_limit_and_structural_indentation_boundaries():
    requirements = REQUIREMENTS.replace(b"A requirement", ("💡" * 256).encode())
    requirements = (
        b"\n".join(b"   " + line + b"   " for line in requirements.split(b"\n") if line) + b"\n"
    )
    value, _ = preview(requirements)
    assert value["machine_blocking_codes"] == []
    assert len(value["excerpts"]["requirements"][0]["title_excerpt"]) == 256


@pytest.mark.parametrize(
    "placement", ["outside", "feature", "other-section", "after-level-five", "numbered", "empty"]
)
def test_acceptance_definition_requires_its_own_requirement_section(placement):
    requirements, design = REQUIREMENTS, DESIGN
    if placement == "outside":
        requirements += b"- AC-X: Elsewhere.\n"
    elif placement == "feature":
        design = design.replace(b"Use the existing owner.", b"- AC-X: Elsewhere.")
    elif placement == "other-section":
        requirements = requirements.replace(b"Acceptance Criteria", b"Notes")
    elif placement == "after-level-five":
        requirements = requirements.replace(b"- AC-A", b"##### Extra\n- AC-A")
    elif placement == "numbered":
        requirements = requirements.replace(b"- AC-A", b"1. AC-A")
    else:
        requirements = requirements.replace(b"AC-A: Observe the declared result.", b"AC-A: ")
    value, _ = preview(requirements, design)
    assert "SPECIFICATION_AC_INVALID" in value["machine_blocking_codes"]


def test_ac_continuation_ends_at_heading_or_any_list_item():
    requirements = REQUIREMENTS.replace(
        b"Observe the declared result.\n",
        "First line.\n  Continued 💡.\n+ unrelated bullet\nDo not include.\n".encode(),
    )
    value, _ = preview(requirements)
    anchor = value["inventory"]["acceptance_criteria"][0]["anchor"]
    assert (
        requirements[anchor["start_byte"] : anchor["end_byte"]]
        == "- AC-A: First line.\n  Continued 💡.\n".encode()
    )
    assert "Do not include" not in value["excerpts"]["acceptance_criteria"][0]["text_excerpt"]


@pytest.mark.parametrize("kind", ["requirement", "feature", "ac", "section"])
def test_duplicate_identities_and_owned_sections_block(kind):
    requirements, design = REQUIREMENTS, DESIGN
    if kind == "requirement":
        requirements *= 2
    elif kind == "feature":
        design *= 2
    elif kind == "ac":
        requirements = requirements.replace(
            b"<!-- /REQUIREMENT", b"- AC-A: Duplicate.\n<!-- /REQUIREMENT"
        )
    else:
        design = design.replace(b"<!-- /FEATURE", b"#### Selected Option\nRepeated.\n<!-- /FEATURE")
    value, _ = preview(requirements, design)
    assert any(
        code in value["machine_blocking_codes"]
        for code in ["SPECIFICATION_ID_DUPLICATE", "SPECIFICATION_SECTION_DUPLICATE"]
    )


def test_prose_links_are_not_a_second_parser_or_implicit_dependency_claim():
    requirements = REQUIREMENTS + b"[broken](<unclosed\n![image](anything)\n[ref]: unrelated\n"
    value, _ = preview(requirements)
    assert set(value["inventory"]) == {"requirements", "features", "acceptance_criteria"}
    assert value["machine_blocking_codes"] == []
    assert review_for(value, requirements)[1] == []


@pytest.mark.parametrize("kind", ["requirements", "features", "acceptance"])
def test_extraction_limits_reject_complete_overflow_instead_of_truncating(kind):
    requirements, design, selected = named_pair(100)
    if kind == "requirements":
        requirements += REQUIREMENTS.replace(b"REQ-A", b"REQ-100").replace(b"AC-A", b"AC-100")
    elif kind == "features":
        design += DESIGN.replace(b"FEAT-A", b"FEAT-100").replace(b"REQ-A", b"REQ-0")
    else:
        requirements = REQUIREMENTS.replace(
            b"- AC-A: Observe the declared result.\n",
            b"".join(f"- AC-{i}: Result.\n".encode() for i in range(513)),
        )
        design, selected = DESIGN, ["AC-0"]
    with pytest.raises(LimitError):
        preview(requirements, design, selected)


def test_maximum_inventory_and_complete_selected_set_are_distinct_limits():
    requirements = REQUIREMENTS.replace(
        b"- AC-A: Observe the declared result.\n",
        b"".join(f"- AC-{i}: Result.\n".encode() for i in range(512)),
    )
    value, _ = preview(requirements, acceptance_ids=[f"AC-{i}" for i in range(100)])
    assert len(value["inventory"]["acceptance_criteria"]) == 512
    assert "SPECIFICATION_ACCEPTANCE_COVERAGE_INCOMPLETE" in review_for(value, requirements)[1]
    reqs, feats, selected = named_pair(100)
    value, _ = preview(reqs, feats, selected)
    assert len(value["inventory"]["requirements"]) == len(value["inventory"]["features"]) == 100
    assert review_for(value, reqs, feats)[1] == []


def test_selected_ids_must_equal_all_included_acs_not_a_favorable_subset():
    requirements = REQUIREMENTS.replace(
        b"<!-- /REQUIREMENT", b"- AC-B: Another outcome.\n<!-- /REQUIREMENT"
    )
    for selected in [["AC-A"], ["AC-A", "AC-B", "AC-UNKNOWN"]]:
        value, _ = preview(requirements, acceptance_ids=selected)
        assert "SPECIFICATION_ACCEPTANCE_COVERAGE_INCOMPLETE" in review_for(value, requirements)[1]
    value, _ = preview(requirements, acceptance_ids=["AC-B", "AC-A"])
    assert review_for(value, requirements)[1] == []
    assert value["source"]["acceptance_ids"] == ["AC-B", "AC-A"]


@pytest.mark.parametrize(
    "change", ["no-feature", "no-ac", "no-selected", "no-alternatives", "empty-option"]
)
def test_included_scope_requires_coverage_and_nonempty_design_sections(change):
    requirements, design = REQUIREMENTS, DESIGN
    if change == "no-feature":
        design = b"No feature."
    elif change == "no-ac":
        requirements = requirements.replace(b"- AC-A: Observe the declared result.\n", b"")
    elif change == "no-selected":
        design = design.replace(b"#### Selected Option", b"#### Notes")
    elif change == "no-alternatives":
        design = design.replace(b"#### Alternatives Considered", b"#### Notes")
    else:
        design = design.replace(b"Use the existing owner.", b"   ")
    value, _ = preview(requirements, design)
    blockers = review_for(value, requirements, design)[1]
    assert any(
        code in blockers
        for code in ["SPECIFICATION_REQUIREMENT_UNCOVERED", "SPECIFICATION_DESIGN_SECTION_MISSING"]
    )


def dispositions(*states):
    return [
        {
            "requirement_id": f"REQ-{i}",
            "disposition": state,
            "rationale": None if state == "included" else "Explicit scope decision.",
            "replacement_requirement_ids": [],
        }
        for i, state in enumerate(states)
    ]


def test_deferred_and_rejected_scope_are_recorded_and_not_selected():
    requirements, design, _ = named_pair(3)
    value, _ = preview(requirements, design, ["AC-0"])
    supplied = dispositions("included", "deferred", "rejected")
    review, blockers = review_for(value, requirements, design, dispositions=supplied)
    assert blockers == [] and review["dispositions"] == supplied


def test_supersession_chains_terminate_at_included_requirements():
    requirements, design, _ = named_pair(3)
    value, _ = preview(requirements, design, ["AC-2"])
    supplied = dispositions("superseded", "superseded", "included")
    supplied[0]["replacement_requirement_ids"] = ["REQ-1", "REQ-2"]
    supplied[1]["replacement_requirement_ids"] = ["REQ-2"]
    review, blockers = review_for(value, requirements, design, dispositions=supplied)
    assert blockers == [] and review["dispositions"] == supplied


@pytest.mark.parametrize(
    "problem",
    [
        "self",
        "cycle",
        "dangling",
        "duplicate",
        "deferred-terminal",
        "rejected-terminal",
        "empty",
        "missing",
        "repeated",
        "forged",
        "rationale",
        "included-replacement",
    ],
)
def test_invalid_disposition_graph_is_rejected(problem):
    requirements, design, _ = named_pair(3)
    value, _ = preview(requirements, design, ["AC-2"])
    supplied = dispositions("superseded", "superseded", "included")
    supplied[0]["replacement_requirement_ids"] = ["REQ-1"]
    supplied[1]["replacement_requirement_ids"] = ["REQ-2"]
    if problem == "self":
        supplied[0]["replacement_requirement_ids"] = ["REQ-0"]
    elif problem == "cycle":
        supplied[1]["replacement_requirement_ids"] = ["REQ-0"]
    elif problem == "dangling":
        supplied[0]["replacement_requirement_ids"] = ["REQ-MISSING"]
    elif problem == "duplicate":
        supplied[0]["replacement_requirement_ids"] = ["REQ-1", "REQ-1"]
    elif problem.endswith("-terminal"):
        supplied[2].update(disposition=problem.split("-")[0], rationale="Explicit reason.")
    elif problem == "empty":
        supplied[0]["replacement_requirement_ids"] = []
    elif problem == "missing":
        supplied.pop()
    elif problem == "repeated":
        supplied.append(dict(supplied[0]))
    elif problem == "forged":
        supplied[0]["ready"] = True
    elif problem == "rationale":
        supplied[0]["rationale"] = "  "
    else:
        supplied[2]["replacement_requirement_ids"] = ["REQ-0"]
    with pytest.raises(InputError):
        review_for(value, requirements, design, dispositions=supplied)


def question(identity="Q-1", answer=None):
    return {
        "question_id": identity,
        "text": "Is the scope complete?",
        "anchors": [{"document": "requirements", "start_byte": 0, "end_byte": 1}],
        "answer": answer,
    }


def test_questions_dependencies_and_statement_are_explicit_anchored_review():
    value, _ = preview()
    supplied = question()
    review, blockers = review_for(value, questions=[supplied])
    assert "SPECIFICATION_QUESTION_UNRESOLVED" in blockers
    assert review["questions"][0]["anchors"][0]["sha256"] == hashlib.sha256(b"<").hexdigest()
    supplied["answer"] = {
        "text": "Reviewed against the full pair.",
        "anchors": [{"document": "design", "start_byte": 0, "end_byte": len(DESIGN)}],
    }
    assert review_for(value, questions=[supplied])[1] == []
    dependency = {
        "description": "The normative external policy remains unavailable.",
        "anchors": supplied["anchors"],
    }
    assert (
        "SPECIFICATION_EXTERNAL_NORMATIVE_DEPENDENCY"
        in review_for(value, questions=[supplied], external_normative_dependencies=[dependency])[1]
    )


@pytest.mark.parametrize("question_id", ["Q.1", " Q", "", "-Q", "é", "x" * 129])
def test_question_ids_are_closed_ascii(question_id):
    value, _ = preview()
    with pytest.raises(InputError):
        review_for(value, questions=[question(question_id)])


def test_repeated_question_ids_and_empty_anchors_are_rejected():
    value, _ = preview()
    with pytest.raises(InputError):
        review_for(value, questions=[question(), question()])
    with pytest.raises(InputError):
        review_for(value, review_statement={"text": "Reviewed.", "anchors": []})


@pytest.mark.parametrize("text", ["", " \n", "a\x00b", "\ud800", "\udfff", "x" * 2049])
def test_every_submitted_narrative_is_strict_bounded_unicode(text):
    value, _ = preview()
    for field in ["question", "answer", "dependency", "statement", "rationale"]:
        supplied = command(value)
        if field == "question":
            supplied["questions"] = [{**question(), "text": text}]
        elif field == "answer":
            supplied["questions"] = [
                question(answer={"text": text, "anchors": question()["anchors"]})
            ]
        elif field == "dependency":
            supplied["external_normative_dependencies"] = [
                {"description": text, "anchors": question()["anchors"]}
            ]
        elif field == "statement":
            supplied["review_statement"]["text"] = text
        else:
            supplied["dispositions"][0].update(disposition="deferred", rationale=text)
        with pytest.raises(InputError):
            validate_review(supplied, value, REQUIREMENTS, DESIGN)


def test_total_anchor_and_question_dependency_bounds():
    value, _ = preview()
    anchor = question()["anchors"][0]
    assert (
        review_for(value, review_statement={"text": "Reviewed.", "anchors": [anchor] * 64})[1] == []
    )
    with pytest.raises(LimitError):
        review_for(value, review_statement={"text": "Reviewed.", "anchors": [anchor] * 65})
    with pytest.raises(LimitError):
        review_for(
            value,
            questions=[question(f"Q-{i}") for i in range(64)],
            external_normative_dependencies=[{"description": "Policy.", "anchors": [anchor]}],
        )


def test_final_command_exact_byte_limit_is_not_silently_trimmed():
    value, _ = preview()
    supplied = command(value)
    for count in range(2, 64):
        supplied["questions"] = [{**question(f"Q-{i}"), "text": "x" * 2048} for i in range(count)]
        supplied["questions"][-1]["text"] = ""
        supplied["questions"][-2]["text"] = ""
        remaining = 65536 - len(canonical_json(supplied))
        if 2 <= remaining <= 4096:
            first = min(2048, remaining - 1)
            supplied["questions"][-2]["text"] = "x" * first
            remaining -= first
            supplied["questions"][-1]["text"] = "x" * remaining
            break
    else:
        raise AssertionError("Bounded command fixture missing")
    assert len(canonical_json(supplied)) == 65536
    review, blockers = validate_review(supplied, value, REQUIREMENTS, DESIGN)
    assert review["questions"][-1]["text"] == "x" * remaining and blockers == [
        "SPECIFICATION_QUESTION_UNRESOLVED"
    ]
    supplied["review_statement"]["text"] += "x"
    assert len(canonical_json(supplied)) == 65537
    with pytest.raises(LimitError):
        validate_review(supplied, value, REQUIREMENTS, DESIGN)


def test_physical_line_count_does_not_expand_inventory_memory():
    import tracemalloc

    requirements = b"x\n" * 32768 + REQUIREMENTS
    tracemalloc.start()
    try:
        value, _ = preview(requirements)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert value["machine_blocking_codes"] == []
    assert peak < 4 * 1024 * 1024


@pytest.mark.parametrize("filler", [b"x\n", b"\n", b"- ordinary\n", b"##### ordinary\n"])
def test_full_document_byte_limit_keeps_streaming_inventory(filler):
    import tracemalloc

    count = (1048576 - len(REQUIREMENTS)) // len(filler)
    requirements = (
        filler * count + b" " * (1048576 - len(REQUIREMENTS) - len(filler) * count) + REQUIREMENTS
    )
    # End ordinary filler on a physical boundary before the structural marker.
    requirements = requirements[: -len(REQUIREMENTS)] + b"\n" + REQUIREMENTS
    requirements = requirements[1:]
    assert len(requirements) == 1048576
    tracemalloc.start()
    try:
        value, _ = preview(requirements)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert len(value["inventory"]["requirements"]) == 1
    assert value["machine_blocking_codes"] == []
    assert peak < 8 * 1024 * 1024


def test_duplicate_section_facts_remain_bounded_and_blocked():
    design = DESIGN.replace(b"<!-- /FEATURE", b"#### Selected Option\n" * 10000 + b"<!-- /FEATURE")
    value, _ = preview(design=design)
    assert "SPECIFICATION_SECTION_DUPLICATE" in value["machine_blocking_codes"]
    assert len(value["inventory"]["features"][0]["sections"]) == 2
    assert "SPECIFICATION_SECTION_DUPLICATE" in review_for(value, design=design)[1]


def test_acceptance_overflow_stops_before_hashing_the_extra_definition(monkeypatch):
    from ai_support.cloud_workspaces import specification_readiness as module

    requirements = REQUIREMENTS.replace(
        b"- AC-A: Observe the declared result.\n",
        b"".join(f"- AC-{i}: Result.\n".encode() for i in range(10000)),
    )
    original = module._Document.anchor
    ac_anchors = []

    def track(document, start, end):
        if document.raw[start : start + 5] == b"- AC-":
            ac_anchors.append(start)
        return original(document, start, end)

    monkeypatch.setattr(module._Document, "anchor", track)
    with pytest.raises(LimitError):
        preview(requirements)
    assert len(ac_anchors) == 512


def test_preview_response_overflow_rejects_instead_of_returning_partial_inventory():
    requirements, design = [], []
    selected = []
    for i in range(100):
        req = "REQ-" + "A" * 120 + f"{i:04d}"
        feat = "FEAT-" + "A" * 119 + f"{i:04d}"
        acs = []
        for j in range(5):
            ac = "AC-" + "A" * 121 + f"{i * 5 + j:04d}"
            acs.append(f"- {ac}: " + "💡" * 256 + "\n")
            if i == 0:
                selected.append(ac)
        requirements.append(
            f"<!-- REQUIREMENT: {req} status=active priority=P0 type=feature -->\n### {req}: "
            + "💡" * 256
            + "\n#### Acceptance Criteria\n"
            + "".join(acs)
            + f"<!-- /REQUIREMENT: {req} -->\n"
        )
        design.append(
            f"<!-- FEATURE: {feat} reqs={req} status=ready delivery=unassessed priority=P0 version=1 -->\n### {feat}: "
            + "💡" * 256
            + "\n#### Selected Option\nOne.\n#### Alternatives Considered\nTwo.\n"
            + f"<!-- /FEATURE: {feat} -->\n"
        )
    requirements, design = "".join(requirements).encode(), "".join(design).encode()
    assert len(requirements) <= 1048576 and len(design) <= 1048576
    with pytest.raises(LimitError, match="Preview response"):
        preview(requirements, design, selected)


@pytest.mark.parametrize(
    "mutation",
    [
        "float-revision",
        "bool-revision",
        "scope",
        "digest",
        "document-pin",
        "extra",
        "duplicate-selected",
        "empty-selected",
        "selected-limit",
    ],
)
def test_preview_provenance_uses_closed_exact_source_and_proposal(mutation):
    proposal, source = inputs()
    if mutation == "float-revision":
        proposal["revision"] = 1.0
    elif mutation == "bool-revision":
        proposal["revision"] = True
    elif mutation == "scope":
        proposal["tenant_id"] = "other"
    elif mutation == "digest":
        proposal["digest"] = "0" * 64
    elif mutation == "document-pin":
        source["requirements"]["sha256"] = "0" * 64
    elif mutation == "extra":
        source["verified"] = True
    elif mutation == "duplicate-selected":
        source["acceptance_ids"] *= 2
    elif mutation == "empty-selected":
        source["acceptance_ids"] = []
    else:
        source["acceptance_ids"] = [f"AC-{i}" for i in range(101)]
    with pytest.raises(InputError):
        build_preview(proposal, source, REQUIREMENTS, DESIGN)


@pytest.mark.parametrize(
    "mutation",
    [
        "preview-inventory",
        "preview-digest",
        "expected_revision",
        "digest",
        "preview_digest",
        "extra-ready",
        "extra-reviewer",
        "anchor-authority",
        "anchor-document",
    ],
)
def test_client_fields_cannot_supply_authoritative_readiness_or_guards(mutation):
    value, _ = preview()
    supplied = command(value)
    if mutation == "preview-inventory":
        value["inventory"]["features"] = []
    elif mutation == "preview-digest":
        value["preview_digest"] = "0" * 64
    elif mutation == "expected_revision":
        supplied[mutation] = 1.0
    elif mutation in {"digest", "preview_digest"}:
        supplied[mutation] = "0" * 64
    elif mutation.startswith("extra-"):
        supplied[mutation.removeprefix("extra-")] = True
    elif mutation == "anchor-authority":
        supplied["review_statement"]["anchors"][0]["sha256"] = "0" * 64
    else:
        supplied["review_statement"]["anchors"][0]["document"] = "other"
    with pytest.raises(InputError):
        validate_review(supplied, value, REQUIREMENTS, DESIGN)


def test_preview_and_review_do_not_mutate_inputs_and_array_order_is_identity():
    from copy import deepcopy

    requirements = REQUIREMENTS.replace(b"<!-- /REQUIREMENT", b"- AC-B: Second.\n<!-- /REQUIREMENT")
    proposal, source = inputs(requirements, acceptance_ids=["AC-A", "AC-B"])
    original_proposal, original_source = deepcopy(proposal), deepcopy(source)
    value, raw = build_preview(proposal, source, requirements, DESIGN)
    supplied = command(value, questions=[question("Q-B"), question("Q-A")])
    before = deepcopy(supplied)
    review, blockers = validate_review(supplied, value, requirements, DESIGN)
    assert supplied == before and proposal == original_proposal and source == original_source
    assert [q["question_id"] for q in review["questions"]] == ["Q-B", "Q-A"]
    args = (
        "assessment",
        value["proposal"],
        value["preview_digest"],
        review,
        blockers,
        {"tenant_id": "tenant", "principal_id": "reviewer"},
        "2026-12-04T00:00:00.000001Z",
    )
    first = assessment_identity(*args)[2]
    review["questions"].reverse()
    assert assessment_identity(*args)[2] != first
    source["acceptance_ids"].reverse()
    proposal["digest"] = hashlib.sha256(canonical_json(source)).hexdigest()
    second, second_raw = build_preview(proposal, source, requirements, DESIGN)
    assert second_raw != raw and second["preview_digest"] != value["preview_digest"]


@pytest.mark.parametrize(
    "timestamp",
    [
        "2026-12-04T00:00:00Z",
        "2026-12-04T00:00:00.000001+00:00",
        "2026-02-30T00:00:00.000001Z",
        "2026-12-04T00:00:60.000001Z",
    ],
)
def test_assessment_time_is_exact_calendar_utc_microseconds(timestamp):
    value, _ = preview()
    review, blockers = review_for(value)
    with pytest.raises(InputError):
        assessment_identity(
            "assessment",
            value["proposal"],
            value["preview_digest"],
            review,
            blockers,
            {"tenant_id": "tenant", "principal_id": "actor"},
            timestamp,
        )


def test_assessment_digest_excludes_no_semantic_field_and_rejects_floats():
    value, _ = preview()
    review, blockers = review_for(value)
    reviewer = {"tenant_id": "tenant", "principal_id": "actor"}
    args = [
        "assessment",
        value["proposal"],
        value["preview_digest"],
        review,
        blockers,
        reviewer,
        "2026-12-04T00:00:00.000001Z",
    ]
    original = assessment_identity(*args)[2]
    for index, replacement in [
        (0, "other-assessment"),
        (2, "0" * 64),
        (5, {"tenant_id": "tenant", "principal_id": "other"}),
        (6, "2026-12-04T00:00:00.000002Z"),
    ]:
        changed = list(args)
        changed[index] = replacement
        assert assessment_identity(*changed)[2] != original
    reviewer["tenant_id"] = "other"
    with pytest.raises(InputError):
        assessment_identity(*args)
    reviewer["tenant_id"] = "tenant"
    review["review_statement"]["anchors"][0]["start_byte"] = 0.0
    with pytest.raises(InputError):
        assessment_identity(*args)
