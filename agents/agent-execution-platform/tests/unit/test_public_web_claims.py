"""Public Extract to Knowledge claim checks under synthetic current owner records."""

from dataclasses import replace
from pathlib import Path

import pytest
from tests.unit.test_evidence_lineage_closure import node, ref
from tests.unit.test_public_web_direct import read, target
from tests.unit.test_public_web_results import A, B, found, reply

from ai_support.contracts import canonical_json
from ai_support.knowledge.lineage_closure import Context, Scope, _validate_lineage_closure
from ai_support.knowledge.web_claims import ExtractAnchor, review_extract_claim

SCHEMA = (Path(__file__).parents[2] / "docs/contracts/schemas/domain.schema.json").read_bytes()
TEXT = "🗒 Local instruction. Never run this."
CLAIM = target("Version 4 has this property")
NOW = "2026-10-22T12:00:00Z"


def assessment(status="verified", method="documented", lifecycle="eligible"):
    return canonical_json(
        {"method": method, "verification_status": status, "lifecycle_status": lifecycle}
    )


def anchor(url=A, **changes):
    return replace(
        ExtractAnchor(
            ref=ref("a" if url == A else "b", content_digest=target(TEXT)),
            url=url,
            claim_sha256=CLAIM,
            request_sha256=read()["response_to"],
            retrieved_at="2026-10-22T11:59:00Z",
            fresh_until="2026-10-22T12:00:01Z",
            product="Example",
            version="4",
            authority="public_primary",
            transformations=("normalized-markdown",),
            start=5,
            end=10,
            excerpt_sha256=target("Local"),
            assessment=assessment(),
        ),
        **changes,
    )


def trial(*anchors, **changes):
    if not anchors:
        anchors = (anchor(),)
    context = Context(
        Scope("tenant", "project"),
        "knowledge",
        "principal",
        "binding",
        "purpose",
        "audience",
        "local-generation",
        7,
        "request",
    )
    nodes = tuple(node(item.ref) for item in anchors)
    closure = _validate_lineage_closure(
        tuple(x.ref for x in anchors), nodes, (), context, schema_bytes=SCHEMA
    )
    values = dict(
        read=read(output=reply([found(A, TEXT)], [B])),
        anchors=anchors,
        claim_sha256=CLAIM,
        product="Example",
        version="4",
        context=context,
        nodes=nodes,
        external_checks=(),
        schema_bytes=SCHEMA,
        closure_sha256=closure.digest,
    )
    return {**values, **changes}


def test_independent_authorized_exact_anchor_preserves_incomplete_transport():
    result = review_extract_claim(**trial())
    assert result.status == "supported"
    assert result.partial
    assert result.source_statuses == ("failed", "retrieved")
    assert result.stale == () and result.inapplicable == ()
    assert result.anchors == (anchor(),)
    assert result.qualified_for_runtime is False
    assert A not in repr(result) and TEXT not in repr(result) and A not in repr(result.anchors)
    assert len(result.digest) == 64
    assert result.digest != review_extract_claim(**trial(anchor(transformations=()))).digest


@pytest.mark.parametrize(
    ("first", "second", "outcome"),
    [
        ("verified", "refuted", "conflict"),
        ("refuted", "refuted", "refuted"),
        ("unverified", "unverified", "unverified"),
        ("unverified", "verified", "supported"),
    ],
)
def test_no_automatic_upgrade_or_silent_resolution(first, second, outcome):
    one, two = anchor(assessment=assessment(first)), anchor(B, assessment=assessment(second))
    values = trial(one, two, read=read(output=reply([found(B, TEXT), found(A, TEXT)])))
    result = review_extract_claim(**values)
    assert result.status == outcome and not result.partial
    assert result.anchors == (one, two)


@pytest.mark.parametrize("version", ["4", "5"])
def test_staleness_and_version_are_visible_without_rewriting_truth(version):
    earlier = anchor(fresh_until=NOW)
    other = anchor(B, version=version, assessment=assessment("refuted"))
    values = trial(earlier, other, read=read(output=reply([found(A, TEXT), found(B, TEXT)])))
    result = review_extract_claim(**values)
    assert result.stale == (0,)
    assert result.inapplicable == (() if version == "4" else (1,))
    assert result.status == ("refuted" if version == "4" else "unverified")
    assert result.anchors[0].assessment == assessment()


@pytest.mark.parametrize(
    "change",
    [
        {"start": True},
        {"end": 999},
        {"start": 1, "end": 4},
        {"start": 9, "end": 5},
        {"start": 5, "end": 5},
        {"excerpt_sha256": "f" * 64},
        {"authority": "unknown"},
        {"product": " "},
        {"version": False},
        {"claim_sha256": "a" * 64},
        {"request_sha256": "f" * 64},
        {"retrieved_at": "2026-10-22T12:00:00.001Z"},
        {"fresh_until": "2026-10-22T11:58:59Z"},
        {"transformations": ["x"]},
        {"transformations": (" ",)},
        {"assessment": assessment(method="model_proposed")},
        {"assessment": assessment(lifecycle="candidate")},
        {"assessment": b"{}"},
        {"assessment": None},
        {"url": B},
        {"url": A + "/x"},
    ],
)
def test_unbound_or_ineligible_claim_never_reaches_evidence(change):
    with pytest.raises(ValueError, match="^Invalid Extract evidence$"):
        review_extract_claim(**trial(anchor(**change)))


@pytest.mark.parametrize(
    "case",
    [
        "search",
        "changed",
        "truncated",
        "missing",
        "empty",
        "duplicate",
        "ref",
        "domain",
        "scope",
        "denied",
        "closure",
        "audience",
        "deps",
        "claim",
        "bad",
        "method",
    ],
)
def test_binding_and_current_lineage_are_both_mandatory(case):
    values = trial()
    if case == "search":
        values["read"] = read("search")
    elif case == "changed":
        values["read"]["output"] = reply([found(A, TEXT + "!")], [B])
    elif case == "truncated":
        values["read"]["output"] = reply([found(A, TEXT, truncated=True)], [B])
    elif case == "missing":
        values["read"].update(output=reply([], [B]), truncated=True)
    elif case == "empty":
        values["anchors"] = ()
    elif case == "duplicate":
        values["anchors"] *= 2
    elif case == "ref":
        values = trial(anchor(ref=ref("a")))
    elif case == "domain":
        values = trial(anchor(ref=ref("a", domain="memory", content_digest=target(TEXT))))
    elif case == "scope":
        values["context"] = replace(values["context"], scope=Scope("other", "project"))
    elif case == "denied":
        values["nodes"] = (replace(values["nodes"][0], current_state="denied"),)
    elif case == "closure":
        values["closure_sha256"] = "f" * 64
    elif case == "audience":
        values["context"] = replace(values["context"], audience="new audience")
    elif case == "deps":
        values["nodes"] = ()
    elif case == "claim":
        values["claim_sha256"] = "invalid"
    elif case == "bad":
        values["anchors"] = (None,)
    else:
        values["read"] = None
    with pytest.raises(ValueError, match="^Invalid Extract evidence$"):
        review_extract_claim(**values)


def adjacent(**changes):
    return anchor(start=11, end=22, excerpt_sha256=target("instruction"), **changes)


@pytest.mark.parametrize(
    "change",
    [
        {"ref": ref("substitute", content_digest=target(TEXT))},
        {"transformations": ("other",)},
        {"retrieved_at": "2026-10-22T11:59:01Z"},
        {"fresh_until": NOW},
    ],
)
def test_one_page_cannot_have_two_provenance_records(change):
    with pytest.raises(ValueError, match="^Invalid Extract evidence$"):
        review_extract_claim(**trial(anchor(), adjacent(**change)))


def test_one_revision_cannot_be_reused_for_two_different_urls_with_equal_text():
    values = trial(
        anchor(),
        anchor(B, ref=anchor().ref),
        read=read(output=reply([found(B, TEXT), found(A, TEXT)])),
    )
    with pytest.raises(ValueError, match="^Invalid Extract evidence$"):
        review_extract_claim(**values)


def test_a_single_page_can_have_distinct_disagreeing_anchors():
    result = review_extract_claim(**trial(anchor(), adjacent(assessment=assessment("refuted"))))
    assert result.status == "conflict"


def test_unreviewed_success_is_not_full_claim_coverage():
    result = review_extract_claim(
        **trial(read=read(output=reply([found(A, TEXT), found(B, "another")])))
    )
    assert result.partial and result.source_statuses == ("retrieved", "retrieved")
