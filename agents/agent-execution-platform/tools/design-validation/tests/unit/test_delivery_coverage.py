"""Delivery accounting controls; synthetic routing never supplies acceptance evidence."""

import copy
import hashlib
import json
from collections import Counter
from pathlib import Path

import pytest

from aep_design_validation import delivery_coverage as delivery
from aep_design_validation import validation
from aep_design_validation.delivery_units import document_units
from aep_design_validation.snapshot import InvalidInput, Snapshot

ROOT = Path(__file__).resolve().parents[4]
MISSING_DEFINITIONS = {f"SLICE-{number:03d}" for number in (1, 2, 3, 4, 5, 9, 10, 11, 12, 20)}
SOURCE_ITEMS = (
    "docs/contracts/design-extractions/"
    "b6ed575d6bf760ccf2f2a54c5ac0dd2ed4a9aedfe71bf9be65acda13a52c756c/source-items.json"
)


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


class CapturedDocuments:
    """An in-memory snapshot, explicitly not filesystem/provenance qualification."""

    def __init__(self):
        self.documents = {}
        self.data = {}
        self.json = {}

    def put(self, name, value):
        raw = value if isinstance(value, bytes) else encoded(value)
        self.documents[name] = raw
        self.data[name] = raw
        if name.endswith(".json") and "/design-extractions/" not in name:
            self.json[name] = json.loads(raw)

    def load(self, name):
        return copy.deepcopy(self.json["docs/contracts/" + name])

    def resolve(self, source, reference):
        return Snapshot.resolve(self, source, reference)

    def unchanged(self):
        return None

    def hashes(self):
        return {name: sha(raw) for name, raw in sorted(self.data.items())}


def program_fixture():
    missing = sorted(MISSING_DEFINITIONS)
    return {
        "origin": {"original_program_sha256": "a" * 64},
        "slices": [
            {"id": f"SLICE-{number:03d}", "phase": "Phase-8A", "criteria": ["TEST-001"]}
            for number in range(1, 191)
            if f"SLICE-{number:03d}" not in MISSING_DEFINITIONS
        ],
        "historical_completions": [
            {"id": identity, "phase": "Phase-8A", "result": "retained historical receipt"}
            for identity in missing
        ],
        "phases": [
            {"id": "Phase-8A", "depends_on": [], "exit_criteria": ["foundation"]},
            {"id": "Phase-8B", "depends_on": ["Phase-8A"], "exit_criteria": ["integration"]},
        ],
        "criteria": {
            "TEST-001": {
                "direct_definition": {"definition": {"id": "TEST-001", "expect": "old"}},
                "sources": [{"path": "docs/guide.md"}, {"path": "docs/contracts/acceptance.json"}],
            },
            "SchemaDefinition:Stable": {
                "direct_definition": {"definition": {"type": "string"}},
                "sources": [{"path": "docs/contracts/schemas/domain.schema.json"}],
            },
        },
    }


@pytest.fixture
def candidate(monkeypatch):
    """Shape validation is deliberately permissive here; relational checks are real.

    The recovered-file checksum, fixture discovery and human-report rendering
    are replaced by explicit small fixture seams.
    The real-map smoke below exercises the real schema and captured provenance.
    """
    snapshot = CapturedDocuments()
    snapshot.put(
        "docs/requirements.md", b"### REQ-011: Federation\nA.\n\n### REQ-032: Security\nB.\n"
    )
    snapshot.put("docs/design.md", b"### FEAT-011: Federation\nC.\n\n### FEAT-032: Security\nD.\n")
    snapshot.put(
        "docs/contracts/implementation.json",
        {
            "packages": [
                {
                    "id": "PKG-A",
                    "conformance_obligations": ["TEST-001"],
                    "completion_checks": [{"id": "CHECK-001", "expect": "ready"}],
                },
                {"id": "PKG-B", "conformance_obligations": ["TEST-001"], "completion_checks": []},
            ]
        },
    )
    snapshot.put(
        "docs/contracts/acceptance.json", {"tests": [{"id": "TEST-001", "expect": "current"}]}
    )
    snapshot.put(
        "docs/contracts/compatibility.json", {"gates": [{"id": "GATE-001", "expect": "compatible"}]}
    )
    snapshot.put(
        "docs/contracts/design-readiness.json",
        {"qualification_inputs": [{"id": "READY-001", "delivery_package": "PKG-A"}]},
    )
    snapshot.put(
        "docs/contracts/protocols.json",
        {"protocols": [{"id": "PROTO-001", "direction": "inbound"}]},
    )
    snapshot.put(
        "docs/contracts/schemas/domain.schema.json",
        {"$defs": {"Stable": {"type": "string"}, "New/~Type": {"type": "object"}}},
    )
    snapshot.put(
        "docs/contracts/openapi.json",
        {
            "paths": {
                "/things/{id}": {
                    "get": {"operationId": "readThing", "summary": "read"},
                    "post": {"operationId": "addThing", "summary": "create"},
                    "parameters": [{"name": "id", "in": "path"}],
                }
            }
        },
    )
    snapshot.put(
        SOURCE_ITEMS, {"items": [{"classification": "api-operation", "original_id": "readThing"}]}
    )
    snapshot.put(
        "docs/contracts/fixtures/example.json",
        {"cases": [{"id": "CASE-001", "expected": "allowed"}]},
    )
    snapshot.put("docs/guide.md", b"# Guide\n\nEvidence remains partial.\n")
    snapshot.put("docs/development/delivery-map.md", b"Synthetic human report.\n")
    snapshot.put("docs/reports/design-closure-2026-11-25/coverage.json", {"signoff_findings": []})
    snapshot.put(delivery.PROGRAM, program_fixture())
    snapshot.put(delivery.SCHEMA, {})
    snapshot.put(delivery.MAP, {})
    groups = {
        "docs/contracts/fixtures/example.json": {
            "/cases": {"case_ids": ["CASE-001"], "family": "synthetic"}
        }
    }
    monkeypatch.setattr(validation, "fixture_inventory", lambda captured: copy.deepcopy(groups))
    monkeypatch.setattr(delivery, "render_report", lambda mapping: "Synthetic human report.\n")
    monkeypatch.setattr(delivery, "PROGRAM_SHA256", sha(snapshot.data[delivery.PROGRAM]))
    program = snapshot.json[delivery.PROGRAM]
    current = delivery.current_obligations(snapshot, program)
    mapping = {
        "basis": {
            "implementation_revision": "24398725385f575d02019ee25b779131fe79c90e",
            "original_program_sha256": program["origin"]["original_program_sha256"],
            "projection_sha256": sha(snapshot.data[delivery.PROGRAM]),
        },
        "slices": delivery.original_index(program),
        "phases": delivery.phase_index(program),
        "current": current,
        "gaps": [
            {"id": identity}
            for identity in [
                "historical-definitions",
                "semantic-clause-review",
                "runtime-requalification",
            ]
        ],
        "overlays": [
            {
                "id": "CURRENT-001",
                "basis": "reviewed-current-relation",
                "requirements": ["REQ-011", "REQ-032"],
                "features": ["FEAT-011", "FEAT-032"],
                "checks": ["CHECK-001"],
                "acceptance": ["TEST-001"],
                "gates": ["GATE-001"],
                "definitions": ["New/~Type"],
                "operations": ["addThing"],
                "fixture_cases": ["docs/contracts/fixtures/example.json#/cases:CASE-001"],
            }
        ],
        "contributions": [
            {
                "id": f"COMPONENT-{number:03d}",
                "commit": f"{number:040x}",
                "provenance": "native" if number < 85 else "unallocated",
                "full_slice_credit": False,
                "candidate_slices": ["SLICE-006"],
                "candidate_checks": ["CHECK-001"],
                "guides": ["docs/guide.md"],
            }
            for number in range(1, 86)
        ],
        "supersessions": [],
        "sources": {},
    }
    for name, raw in snapshot.documents.items():
        mapping["sources"][name] = {
            **delivery.document_binding(name, raw),
            "role": "specification",
            "authority": "historical"
            if "/design-extractions/" in name or name == delivery.PROGRAM
            else "current",
            "requirements": ["REQ-011"],
            "features": ["FEAT-011"],
            "packages": ["PKG-A"],
            "slices": ["SLICE-006"],
            "criteria": ["TEST-001"]
            if name in {"docs/guide.md", "docs/contracts/acceptance.json"}
            else ["SchemaDefinition:Stable"]
            if name == "docs/contracts/schemas/domain.schema.json"
            else [],
            "gaps": ["semantic-clause-review"],
            "semantic_status": "review-needed",
        }
    mapping["summary"] = delivery.coverage_summary(mapping)
    snapshot.json[delivery.MAP] = mapping
    snapshot.data[delivery.MAP] = snapshot.documents[delivery.MAP] = encoded(mapping)
    return snapshot, mapping, program


def failures(snapshot):
    errors = []
    counts = Counter()
    delivery.validate_delivery(
        snapshot,
        lambda condition, message: errors.append(message) if not condition else None,
        counts,
    )
    return errors, counts


def test_original_index_never_synthesizes_absent_definitions_from_completion_evidence():
    program = program_fixture()
    index = delivery.original_index(program)
    assert set(index) == {f"SLICE-{number:03d}" for number in range(1, 191)}
    assert list(index) == sorted(index)
    assert {
        identity for identity, row in index.items() if row["definition_status"] == "unavailable"
    } == MISSING_DEFINITIONS
    assert index["SLICE-001"] == {
        "definition_status": "unavailable",
        "definition": None,
        "historical_completion": program["historical_completions"][0],
    }
    assert index["SLICE-006"] == {
        "definition_status": "recovered",
        "definition": program["slices"][0],
    }


def test_current_obligations_use_current_bytes_exact_locations_and_independent_ownership(candidate):
    snapshot, mapping, _ = candidate
    current = mapping["current"]
    assert set(current) == {
        "requirements",
        "features",
        "packages",
        "checks",
        "acceptance",
        "gates",
        "readiness",
        "protocols",
        "definitions",
        "operations",
        "fixture_cases",
    }
    acceptance = current["acceptance"]["TEST-001"]
    assert acceptance["source"] == "docs/contracts/acceptance.json"
    assert acceptance["locator"] == "/tests/0"
    assert acceptance["definition_sha256"] == sha(encoded({"id": "TEST-001", "expect": "current"}))
    assert acceptance["first_packages"] == ["PKG-A", "PKG-B"]
    assert acceptance["original_definition_relation"] == "changed"
    assert acceptance["original_primary_slices"] == sorted(
        set(mapping["slices"]) - MISSING_DEFINITIONS
    )
    assert current["definitions"]["Stable"]["original_definition_relation"] == "unchanged"
    assert current["definitions"]["New/~Type"]["locator"] == "/$defs/New~1~0Type"
    assert (
        current["definitions"]["New/~Type"]["original_definition_relation"]
        == "no-retained-direct-definition"
    )
    assert current["operations"]["readThing"]["locator"] == "/paths/~1things~1{id}/get"
    assert set(current["operations"]) == {"readThing", "addThing"}
    assert current["readiness"]["READY-001"]["first_packages"] == ["PKG-A"]
    assert set(current["fixture_cases"]) == {"docs/contracts/fixtures/example.json#/cases:CASE-001"}
    assert current["requirements"]["REQ-011"]["definition_sha256"] == sha(
        encoded("### REQ-011: Federation\nA.\n\n")
    )
    assert snapshot.json["docs/contracts/acceptance.json"]["tests"][0]["expect"] == "current"


def test_duplicate_identity_is_rejected_even_when_the_duplicate_definition_matches(candidate):
    snapshot, _, program = candidate
    rows = snapshot.json["docs/contracts/acceptance.json"]["tests"]
    rows.append(copy.deepcopy(rows[0]))
    with pytest.raises(InvalidInput, match="Duplicate delivery identity: acceptance:TEST-001"):
        delivery.current_obligations(snapshot, program)


def test_fixture_definition_hash_includes_payload_not_just_case_identity(candidate):
    snapshot, mapping, program = candidate
    identity = "docs/contracts/fixtures/example.json#/cases:CASE-001"
    before = mapping["current"]["fixture_cases"][identity]
    assert before["definition_sha256"] == sha(encoded({"id": "CASE-001", "expected": "allowed"}))
    snapshot.json["docs/contracts/fixtures/example.json"]["cases"][0]["expected"] = "denied"
    after = delivery.current_obligations(snapshot, program)["fixture_cases"][identity]
    assert after["definition_sha256"] == sha(encoded({"id": "CASE-001", "expected": "denied"}))
    assert after["definition_sha256"] != before["definition_sha256"]
    errors, _ = failures(snapshot)
    assert "Delivery map current obligation definitions or ownership differ" in errors


def test_source_criteria_preserves_broad_edges_and_deduplicates_exact_repeats():
    program = program_fixture()
    program["criteria"]["TEST-001"]["sources"].append({"path": "docs/guide.md"})
    program["criteria"]["SchemaDefinition:Stable"]["sources"].append({"path": "docs/guide.md"})
    assert delivery.source_criteria(program) == {
        "docs/guide.md": ["SchemaDefinition:Stable", "TEST-001"],
        "docs/contracts/acceptance.json": ["TEST-001"],
        "docs/contracts/schemas/domain.schema.json": ["SchemaDefinition:Stable"],
    }


def test_phase_8a_and_8b_keep_separate_dependencies_exits_and_slice_membership():
    program = program_fixture()
    program["slices"][0]["phase"] = "Phase-8B"
    phases = delivery.phase_index(program)
    assert phases[0] == {
        "id": "Phase-0",
        "depends_on": [],
        "slice_ids": [],
        "exit_criteria": [],
        "boundary": "operator-supplied prerequisite outside product implementation",
    }
    indexed = {row["id"]: row for row in phases}
    assert indexed["Phase-8A"]["exit_criteria"] == ["foundation"]
    assert indexed["Phase-8B"]["depends_on"] == ["Phase-8A"]
    assert indexed["Phase-8B"]["exit_criteria"] == ["integration"]
    assert indexed["Phase-8B"]["slice_ids"] == ["SLICE-006"]
    assert "SLICE-006" not in indexed["Phase-8A"]["slice_ids"]
    assert "SLICE-001" in indexed["Phase-8A"]["slice_ids"]
    assert all("not reverified" in row["boundary"] for row in phases[1:])


def test_document_binding_commits_to_raw_bytes_and_complete_ordered_unit_inventory():
    raw = b'{"metadata":{"version":2},"rows":[1,{},[]]}'
    binding = delivery.document_binding("docs/data.json", raw)
    assert binding == {
        "binding": "frozen",
        "sha256": sha(raw),
        "unit_count": 4,
        "unit_manifest_sha256": sha(encoded(document_units("docs/data.json", raw))),
    }
    reformatted = b'{ "rows": [1, {}, []], "metadata": {"version": 2} }\n'
    other = delivery.document_binding("docs/data.json", reformatted)
    assert other["sha256"] != binding["sha256"]
    assert other["unit_manifest_sha256"] == binding["unit_manifest_sha256"]
    changed = delivery.document_binding(
        "docs/data.json", raw.replace(b'"version":2', b'"version":3')
    )
    assert changed["unit_manifest_sha256"] != binding["unit_manifest_sha256"]


@pytest.mark.parametrize(
    "name",
    [
        delivery.MAP,
        "docs/development/delivery-map.md",
        "docs/reports/design-closure-2026-11-25/provenance.json",
    ],
)
def test_only_named_self_referential_documents_use_enclosing_snapshot_binding(name):
    assert delivery.document_binding(name, b"captured by enclosing validation") == {
        "binding": "validation-snapshot",
        "sha256": None,
        "unit_count": None,
        "unit_manifest_sha256": None,
    }


@pytest.mark.parametrize(
    "name",
    [
        delivery.SCHEMA,
        delivery.PROGRAM,
        "docs/delivery-map.json",
        "docs/development/delivery-map-copy.md",
    ],
)
def test_similar_names_schema_and_program_cannot_gain_a_circular_binding_exemption(name):
    raw = b"{}" if name.endswith(".json") else b"# Definition\n"
    binding = delivery.document_binding(name, raw)
    assert binding["binding"] == "frozen"
    assert binding["sha256"] == sha(raw)
    assert binding["unit_count"] > 0
    assert isinstance(binding["unit_manifest_sha256"], str)


def test_complete_synthetic_relationships_pass_without_awarding_acceptance(candidate):
    snapshot, mapping, _ = candidate
    errors, counts = failures(snapshot)
    assert errors == []
    assert counts["delivery_original_slices"] == 190
    assert counts["delivery_open_gaps"] == 3
    summary = mapping["summary"]
    assert summary["recovered_slice_definitions"] == 180
    assert summary["missing_slice_definitions"] == 10
    assert summary["product_acceptance"] == "not-reverified"
    assert summary["new_full_slice_credit"] == 0
    assert summary["semantic_status"] == "document-and-catalog-routing-with-open-gaps"


def test_same_count_wrong_slice_identity_does_not_pass(candidate):
    snapshot, mapping, _ = candidate
    mapping["slices"]["SLICE-191"] = mapping["slices"].pop("SLICE-190")
    errors, _ = failures(snapshot)
    assert "Delivery map slice identity set differs" in errors
    assert "Delivery map original slice definitions differ" in errors


def test_recovered_program_bytes_are_bound_even_if_parsed_definitions_are_unchanged(candidate):
    snapshot, _, _ = candidate
    snapshot.data[delivery.PROGRAM] += b"\n"
    errors, _ = failures(snapshot)
    assert "Recovered program projection changed" in errors


@pytest.mark.parametrize(
    ("field", "message"),
    [
        ("projection_sha256", "Delivery historical source basis differs"),
        ("original_program_sha256", "Delivery historical source basis differs"),
        ("implementation_revision", "Delivery component evidence baseline differs"),
    ],
)
def test_evidence_basis_is_bound_independently_from_current_source_inventory(
    candidate, field, message
):
    snapshot, mapping, _ = candidate
    mapping["basis"][field] = "0" * len(mapping["basis"][field])
    errors, _ = failures(snapshot)
    assert message in errors


def test_known_missing_original_definition_set_is_checked_independently(candidate):
    snapshot, _, program = candidate
    program["historical_completions"][0]["id"] = "SLICE-190"
    errors, _ = failures(snapshot)
    assert "Missing historical definition set differs" in errors


def test_historical_completion_cannot_be_promoted_to_a_recovered_definition(candidate):
    snapshot, mapping, _ = candidate
    mapping["slices"]["SLICE-001"] = {
        "definition_status": "recovered",
        "definition": {"id": "SLICE-001", "criteria": ["TEST-001"]},
    }
    errors, _ = failures(snapshot)
    assert "Delivery map original slice definitions differ" in errors


def test_phase_dependency_cannot_be_collapsed_even_when_slice_set_is_unchanged(candidate):
    snapshot, mapping, _ = candidate
    mapping["phases"][2]["depends_on"] = []
    errors, _ = failures(snapshot)
    assert "Delivery map phase boundaries differ" in errors


@pytest.mark.parametrize(
    "field",
    ["definition_sha256", "source", "locator", "first_packages", "original_definition_relation"],
)
def test_current_identity_match_does_not_mask_definition_location_or_ownership_drift(
    candidate, field
):
    snapshot, mapping, _ = candidate
    row = mapping["current"]["acceptance"]["TEST-001"]
    row[field] = [] if field == "first_packages" else "stale"
    errors, _ = failures(snapshot)
    assert "Delivery map current obligation definitions or ownership differ" in errors


@pytest.mark.parametrize("field", ["sha256", "unit_count", "unit_manifest_sha256", "binding"])
def test_document_commitment_fields_are_independently_checked(candidate, field):
    snapshot, mapping, _ = candidate
    name = "docs/guide.md"
    mapping["sources"][name][field] = 999 if field == "unit_count" else "stale"
    errors, _ = failures(snapshot)
    assert f"Delivery map stale document/unit binding: {name}:{field}" in errors


def test_added_document_requires_a_source_row_even_when_catalog_identities_are_unchanged(candidate):
    snapshot, _, _ = candidate
    snapshot.put("docs/new-guide.md", b"# Newly added obligation\n")
    errors, _ = failures(snapshot)
    assert "Delivery map document inventory differs" in errors


def test_changed_document_bytes_and_block_content_invalidate_retained_bindings(candidate):
    snapshot, _, _ = candidate
    snapshot.put("docs/guide.md", b"# Guide\n\nChanged obligation.\n")
    errors, _ = failures(snapshot)
    assert "Delivery map stale document/unit binding: docs/guide.md:sha256" in errors
    assert "Delivery map stale document/unit binding: docs/guide.md:unit_manifest_sha256" in errors


def test_schema_document_cannot_self_exempt_from_its_own_commitment(candidate):
    snapshot, mapping, _ = candidate
    mapping["sources"][delivery.SCHEMA].update(
        binding="validation-snapshot", sha256=None, unit_count=None, unit_manifest_sha256=None
    )
    errors, _ = failures(snapshot)
    for field in ("binding", "sha256", "unit_count", "unit_manifest_sha256"):
        assert f"Delivery map stale document/unit binding: {delivery.SCHEMA}:{field}" in errors


def test_derived_human_report_cannot_drift_under_its_snapshot_binding(candidate):
    snapshot, _, _ = candidate
    snapshot.put("docs/development/delivery-map.md", b"Misleading human report.\n")
    errors, _ = failures(snapshot)
    assert "Delivery human report differs from the machine map" in errors


@pytest.mark.parametrize(
    "gap", ["historical-definitions", "semantic-clause-review", "runtime-requalification"]
)
def test_known_evidence_gaps_cannot_be_omitted(candidate, gap):
    snapshot, mapping, _ = candidate
    mapping["gaps"] = [row for row in mapping["gaps"] if row["id"] != gap]
    errors, _ = failures(snapshot)
    assert "Delivery map omits known unresolved evidence gaps" in errors


def test_review_needed_document_requires_a_named_open_gap(candidate):
    snapshot, mapping, _ = candidate
    mapping["sources"]["docs/guide.md"]["gaps"] = []
    errors, _ = failures(snapshot)
    assert "Unowned semantic document gap: docs/guide.md" in errors


def test_mapped_document_cannot_have_no_ownership_route(candidate):
    snapshot, mapping, _ = candidate
    name = "docs/reports/design-closure-2026-11-25/coverage.json"
    row = mapping["sources"][name]
    row["semantic_status"] = "mapped-at-document-scope"
    for field in ("requirements", "features", "packages", "slices", "criteria"):
        row[field] = []
    errors, _ = failures(snapshot)
    assert errors == [f"Mapped document has no ownership route: {name}"]


def test_retained_source_criterion_edges_cannot_be_dropped_as_broad_or_inconvenient(candidate):
    snapshot, mapping, _ = candidate
    mapping["sources"]["docs/guide.md"]["criteria"] = []
    errors, _ = failures(snapshot)
    assert "Retained document criterion edges differ: docs/guide.md" in errors


def test_duplicate_gap_names_cannot_hide_missing_gap_ownership(candidate):
    snapshot, mapping, _ = candidate
    mapping["gaps"].append(copy.deepcopy(mapping["gaps"][0]))
    errors, _ = failures(snapshot)
    assert "Duplicate delivery gap ID" in errors


@pytest.mark.parametrize("name", [delivery.PROGRAM, SOURCE_ITEMS])
def test_historical_sources_cannot_claim_current_authority(candidate, name):
    snapshot, mapping, _ = candidate
    mapping["sources"][name]["authority"] = "current"
    errors, _ = failures(snapshot)
    assert f"Historical document promoted to current authority: {name}" in errors


def test_active_contract_cannot_be_demoted_to_historical_authority(candidate):
    snapshot, mapping, _ = candidate
    name = "docs/contracts/acceptance.json"
    mapping["sources"][name]["authority"] = "historical"
    errors, _ = failures(snapshot)
    assert f"Active document demoted to historical/evidence authority: {name}" in errors


@pytest.mark.parametrize(
    ("kind", "identity"), [("definitions", "New/~Type"), ("operations", "addThing")]
)
def test_new_definition_or_api_cannot_be_omitted_from_reviewed_overlay(candidate, kind, identity):
    snapshot, mapping, _ = candidate
    mapping["overlays"][0][kind].remove(identity)
    errors, _ = failures(snapshot)
    assert f"Current additions lack semantic overlay: {kind}" in errors


def test_retained_api_baseline_is_not_limited_to_historical_human_access_criteria(candidate):
    snapshot, mapping, program = candidate
    assert "AccessOperation:readThing" not in program["criteria"]
    assert "readThing" not in mapping["overlays"][0]["operations"]
    assert json.loads(snapshot.documents[SOURCE_ITEMS])["items"][0]["original_id"] == "readThing"
    errors, _ = failures(snapshot)
    assert errors == []


def test_added_fixture_requires_explicit_overlay_despite_document_level_routing(candidate):
    snapshot, mapping, _ = candidate
    mapping["overlays"][0]["fixture_cases"] = []
    errors, _ = failures(snapshot)
    assert "Current additions lack semantic overlay: fixture_cases" in errors


def declare_removed_fixture(snapshot, mapping, classification="schema"):
    """Add retained historical input; this does not declare a replacement decision."""
    source = "docs/contracts/fixtures/removed.json"
    original = source + "#/cases:OLD-001"
    source_items = json.loads(snapshot.documents[SOURCE_ITEMS])
    source_items["items"].append(
        {
            "classification": classification,
            "source_path": source,
            "family_locator": "/cases",
            "original_id": "OLD-001",
        }
    )
    snapshot.put(SOURCE_ITEMS, source_items)
    mapping["sources"][SOURCE_ITEMS].update(
        delivery.document_binding(SOURCE_ITEMS, snapshot.documents[SOURCE_ITEMS])
    )
    mapping["summary"] = delivery.coverage_summary(mapping)
    return {
        "id": "SUPERSESSION-001",
        "kind": "fixture",
        "original": original,
        "current": "docs/contracts/fixtures/example.json#/cases:CASE-001",
        "authority": "docs/guide.md",
        "status": "reviewed-current",
        "gap": None,
        "reason": "retained replacement decision",
    }


@pytest.mark.parametrize(
    "classification",
    ["schema", "http-schema", "synthetic-predicate-or-hybrid", "runtime-plan-not-run"],
)
@pytest.mark.parametrize("has_supersession", [False, True])
def test_removed_fixture_requires_explicit_retained_supersession(
    candidate, classification, has_supersession
):
    snapshot, mapping, _ = candidate
    edge = declare_removed_fixture(snapshot, mapping, classification)
    if has_supersession:
        mapping["supersessions"] = [edge]
    errors, _ = failures(snapshot)
    if has_supersession:
        assert errors == []
    else:
        assert errors == ["Removed fixture supersession set differs"]


@pytest.mark.parametrize("mutation", ["typo", "extra", "duplicate-original"])
def test_fixture_supersessions_must_equal_the_exact_removed_identity_set(candidate, mutation):
    snapshot, mapping, _ = candidate
    edge = declare_removed_fixture(snapshot, mapping)
    mapping["supersessions"] = [edge]
    if mutation == "typo":
        edge["original"] += "-TYPO"
    else:
        extra = {**edge, "id": "SUPERSESSION-002"}
        if mutation == "extra":
            extra["original"] += "-EXTRA"
        mapping["supersessions"].append(extra)
    errors, _ = failures(snapshot)
    assert errors == ["Removed fixture supersession set differs"]


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("authority", "docs/missing.md", "Supersession authority source missing"),
        ("current", "missing-case", "Supersession fixture target missing"),
        ("gap", "missing-gap", "Unverified supersession lacks explicit gap"),
    ],
)
def test_supersession_targets_authority_and_unverified_gap_must_resolve(
    candidate, field, value, message
):
    snapshot, mapping, _ = candidate
    edge = declare_removed_fixture(snapshot, mapping)
    if field == "gap":
        edge["status"] = "candidate-unverified"
    edge[field] = value
    mapping["supersessions"] = [edge]
    errors, _ = failures(snapshot)
    assert errors == [message]


def test_candidate_supersession_keeps_its_gap_and_does_not_award_acceptance(candidate):
    snapshot, mapping, _ = candidate
    edge = declare_removed_fixture(snapshot, mapping)
    edge.update(status="candidate-unverified", gap="semantic-clause-review")
    mapping["supersessions"] = [edge]
    errors, _ = failures(snapshot)
    assert errors == []
    assert mapping["summary"]["product_acceptance"] == "not-reverified"
    assert mapping["summary"]["new_full_slice_credit"] == 0


def test_overlay_cannot_relabel_a_current_relation_as_recovered_history(candidate):
    snapshot, mapping, _ = candidate
    mapping["overlays"][0]["basis"] = "recovered-history"
    errors, _ = failures(snapshot)
    assert "Overlay presented as recovered history" in errors


def test_duplicate_overlay_id_is_not_distinct_semantic_review(candidate):
    snapshot, mapping, _ = candidate
    mapping["overlays"].append(copy.deepcopy(mapping["overlays"][0]))
    errors, _ = failures(snapshot)
    assert errors == ["Duplicate current overlay ID"]


def test_component_receipts_never_award_full_slice_credit(candidate):
    snapshot, mapping, _ = candidate
    mapping["contributions"][0]["full_slice_credit"] = True
    errors, _ = failures(snapshot)
    assert "Component evidence awarded full slice credit" in errors


@pytest.mark.parametrize(
    "mutation", ["missing-native", "misclassified-native", "missing-unallocated"]
)
def test_component_population_must_match_the_fixed_native_and_unallocated_basis(
    candidate, mutation
):
    snapshot, mapping, _ = candidate
    if mutation == "missing-native":
        mapping["contributions"].pop(0)
    elif mutation == "misclassified-native":
        mapping["contributions"][0]["provenance"] = "unallocated"
    else:
        mapping["contributions"].pop()
    errors, _ = failures(snapshot)
    assert "Delivery baseline contribution inventory differs" in errors


def test_duplicate_contribution_commit_is_not_distinct_component_evidence(candidate):
    snapshot, mapping, _ = candidate
    mapping["contributions"][1]["commit"] = mapping["contributions"][0]["commit"]
    errors, _ = failures(snapshot)
    assert "Duplicate delivery contribution commit" in errors


def test_duplicate_contribution_identity_is_rejected_even_with_unique_commits(candidate):
    snapshot, mapping, _ = candidate
    mapping["contributions"][1]["id"] = mapping["contributions"][0]["id"]
    errors, _ = failures(snapshot)
    assert errors == ["Duplicate delivery contribution ID"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("product_acceptance", "passed"),
        ("new_full_slice_credit", 85),
        ("inventory_status", "partial"),
    ],
)
def test_summary_cannot_overstate_structural_or_runtime_proof(candidate, field, value):
    snapshot, mapping, _ = candidate
    mapping["summary"][field] = value
    errors, _ = failures(snapshot)
    assert "Delivery summary differs or overstates proof" in errors


def test_normal_validator_run_executes_delivery_coverage(candidate, monkeypatch):
    snapshot, _, _ = candidate
    for method in (
        "structures",
        "provenance",
        "fixtures",
        "catalogs",
        "navigation",
        "quality_definitions",
        "predicates",
    ):
        monkeypatch.setattr(validation.Validator, method, lambda self: None)
    report = validation.Validator(snapshot).run()
    suites = [row for row in report["suites"] if row["name"] == "delivery-coverage"]
    assert len(suites) == 1
    assert suites[0]["status"] == "pass", report["errors"]
    assert suites[0]["assertions"] > 0
    assert report["counts"]["delivery_original_slices"] == 190
    assert report["status"] == "pass", report["errors"]


def test_real_maintained_map_matches_complete_captured_documents_without_acceptance_credit():
    snapshot = Snapshot(ROOT)
    errors, counts = failures(snapshot)
    assert errors == []
    mapping = snapshot.json[delivery.MAP]
    assert set(mapping["sources"]) == set(snapshot.documents)
    assert counts["delivery_original_slices"] == 190
    assert mapping["summary"]["product_acceptance"] == "not-reverified"
    assert mapping["summary"]["new_full_slice_credit"] == 0
    assert all(row["full_slice_credit"] is False for row in mapping["contributions"])
    snapshot.unchanged()


@pytest.mark.parametrize(
    ("locator", "selectors", "expected", "missing"),
    [
        ("/items/1/name", ["/items", "/items/1"], [0, 1], []),
        ("/items/10/name", ["/items/1"], [0], ["/items/10/name"]),
        ("/a~1b/~0name/value", ["/a~1b/~0name"], [1], []),
        ("/a/b", ["/a/"], [0], ["/a/b"]),
        ("/a//b", ["/a/"], [1], []),
        ("#section/block-2", ["#section/"], [1], []),
        ("#section-two/block-2", ["#section/"], [0], ["#section-two/block-2"]),
        ("#section/block-2", ["#section/", "#section/block-2"], [0, 1], []),
        ("#/block-1", ["#/"], [1], []),
        ("/a", [""], [0], ["/a"]),
        ("", [""], [1], []),
    ],
)
def test_structural_route_prefix_boundaries(locator, selectors, expected, missing):
    routes = [{"selector": selector} for selector in selectors]
    assert delivery.route_unit_counts([{"locator": locator}], routes) == (expected, missing)


def test_duplicate_structural_route_rejects_without_first_or_last_wins():
    with pytest.raises(InvalidInput, match="Duplicate structural route"):
        delivery.route_unit_counts([{"locator": "/a"}], [{"selector": "/a"}, {"selector": "/a"}])


def test_empty_selector_cannot_hide_new_document_fields():
    counts, missing = delivery.route_unit_counts(
        [{"locator": "/known"}, {"locator": "/new"}],
        [{"selector": "/known"}, {"selector": ""}],
    )
    assert counts == [1, 0]
    assert missing == ["/new"]


@pytest.mark.parametrize(
    ("mutation", "expected"),
    [
        (None, None),
        ("digest", "Unit route source changed"),
        ("new-block", "Unrouted structural units"),
        ("unused", "Unused structural route selector"),
        ("requirements", "Unknown unit route requirements"),
        ("checks", "Unknown unit route checks"),
        ("gates", "Unknown unit route gates"),
        ("criteria", "Unknown unit route criterion"),
        ("gap", "Unknown unit route gap"),
        ("unresolved", "Unresolved unit route lacks gap"),
        ("owner", "Unit route lacks an ownership target"),
        ("absent-routes", "Unit-mapped document has no routes"),
    ],
)
def test_reviewed_unit_routes_keep_coverage_ownership_and_gaps_explicit(
    candidate, mutation, expected
):
    snapshot, mapping, _ = candidate
    route = {
        "selector": "#guide/",
        "requirements": ["REQ-011"],
        "features": ["FEAT-011"],
        "criteria": ["TEST-001"],
        "checks": ["CHECK-001"],
        "packages": ["PKG-A"],
        "gates": ["GATE-001"],
        "disposition": "current-contract",
        "rationale": "Scoped owner.",
        "gap": None,
    }
    document = {"source_sha256": sha(snapshot.documents["docs/guide.md"]), "routes": [route]}
    mapping["unit_routes"] = {"docs/guide.md": document}
    mapping["sources"]["docs/guide.md"]["semantic_status"] = "mapped-at-unit-scope"
    if mutation == "digest":
        document["source_sha256"] = "0" * 64
    elif mutation == "new-block":
        snapshot.documents["docs/guide.md"] += b"\n# New owner\nUnassigned.\n"
        document["source_sha256"] = sha(snapshot.documents["docs/guide.md"])
    elif mutation == "unused":
        document["routes"].append({**route, "selector": "#absent/"})
    elif mutation in {"requirements", "checks", "gates", "criteria"}:
        route[mutation] = ["UNKNOWN"]
    elif mutation == "gap":
        route["gap"] = "unknown-gap"
    elif mutation == "unresolved":
        route["disposition"] = "unresolved"
    elif mutation == "owner":
        for field in ("requirements", "features", "criteria", "checks"):
            route[field] = []
    elif mutation == "absent-routes":
        mapping["unit_routes"] = {}
    errors = []
    delivery.validate_unit_routes(
        snapshot, mapping, lambda ok, message: errors.append(message) if not ok else None
    )
    if expected is None:
        assert errors == []
    else:
        assert any(expected in message for message in errors), errors


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        (None, None),
        ("missing-owner", "inventory differs"),
        ("package", "package join differs"),
        ("acceptance", "acceptance join differs"),
        ("check", "check association differs"),
        ("wrong-contract", "canonical contract association differs"),
        ("swapped-contract-and-scope", "canonical contract association differs"),
        ("wrong-scope", "readiness contract association differs"),
        ("source-acceptance", None),
        ("source-acceptance-wrong-owner", "Supplemental acceptance owning contract differs"),
        ("comment-only-owner", "Canonical requirement owning reference differs"),
        ("fence-only-owner", "Canonical requirement owning reference differs"),
        ("inline-code-only-owner", "Canonical requirement owning reference differs"),
        ("multiline-code-only-owner", "Canonical requirement owning reference differs"),
        ("code-split-owner-label", "Canonical requirement owning reference differs"),
        ("escaped-owner", "Canonical requirement owning reference differs"),
        ("image-owner", "Canonical requirement owning reference differs"),
        ("hidden-extra-owner", None),
    ],
)
def test_readiness_domain_joins_follow_declared_gate_chain(candidate, mutation, message):
    snapshot, mapping, _ = candidate
    snapshot.put("docs/contracts/behavior/example.md", b"# Owning domain\n")
    snapshot.put("docs/contracts/behavior/other.md", b"# Different domain\n")
    snapshot.put(
        "docs/requirements.md",
        (
            b"### REQ-011: Federation\n[owning reference](contracts/behavior/example.md)\n"
            b"### REQ-032: Security\n[owning reference](contracts/behavior/example.md)\n"
        ),
    )
    snapshot.json["docs/contracts/design-readiness.json"]["scope_contracts"] = [
        {"delivery_package": "PKG-A", "gates": ["GATE-001"], "contract": "behavior/example.md"},
        {"delivery_package": "PKG-A", "gates": ["GATE-001"], "contract": "behavior/other.md"},
    ]
    snapshot.json["docs/contracts/compatibility.json"]["gates"][0]["acceptance_ids"] = ["TEST-001"]
    snapshot.json["docs/contracts/implementation.json"]["packages"][0]["completion_checks"][0][
        "acceptance_ids"
    ] = ["TEST-001"]
    joins = [
        {
            "requirement": identity,
            "feature": identity.replace("REQ-", "FEAT-"),
            "contract": "docs/contracts/behavior/example.md",
            "scope_selectors": ["/scope_contracts/0"],
            "packages": ["PKG-A"],
            "gates": ["GATE-001"],
            "acceptance": ["TEST-001"],
            "gate_acceptance": ["TEST-001"],
            "source_acceptance": [],
            "checks": ["CHECK-001"],
        }
        for identity in ("REQ-011", "REQ-032")
    ]
    mapping["requirement_owner_joins"] = joins
    if mutation in {
        "comment-only-owner",
        "fence-only-owner",
        "inline-code-only-owner",
        "multiline-code-only-owner",
        "code-split-owner-label",
        "escaped-owner",
        "image-owner",
        "hidden-extra-owner",
    }:
        reference = "[owning reference](contracts/behavior/example.md)"
        hidden = {
            "comment-only-owner": "<!-- " + reference + " -->",
            "fence-only-owner": "```markdown\n" + reference + "\n```",
            "inline-code-only-owner": "`` ` " + reference + " ` ``",
            "multiline-code-only-owner": "``\n" + reference + "\n``",
            "code-split-owner-label": reference.replace("reference", "re`x`ference"),
            "escaped-owner": "\\" + reference,
            "image-owner": "!" + reference,
            "hidden-extra-owner": reference + "\n<!-- " + reference + " -->\n`" + reference + "`",
        }[mutation]
        snapshot.put(
            "docs/requirements.md",
            snapshot.documents["docs/requirements.md"].decode().replace(reference, hidden).encode(),
        )
    elif mutation == "missing-owner":
        joins.pop()
    elif mutation == "package":
        joins[0]["packages"] = ["PKG-B"]
    elif mutation == "acceptance":
        joins[0]["acceptance"] = []
    elif mutation == "check":
        joins[0]["checks"] = []
    elif mutation in {"wrong-contract", "swapped-contract-and-scope"}:
        joins[0]["contract"] = "docs/contracts/behavior/other.md"
        if mutation == "swapped-contract-and-scope":
            joins[0]["scope_selectors"] = ["/scope_contracts/1"]
    elif mutation == "wrong-scope":
        joins[0]["scope_selectors"] = ["/scope_contracts/1"]
    elif mutation in {"source-acceptance", "source-acceptance-wrong-owner"}:
        snapshot.json["docs/contracts/acceptance.json"]["tests"].append(
            {
                "id": "SOURCE-001",
                "contract": "behavior/example.md#criterion"
                if mutation == "source-acceptance"
                else "behavior/other.md#criterion",
            }
        )
        joins[0]["source_acceptance"] = ["SOURCE-001"]
        joins[0]["acceptance"].append("SOURCE-001")
    errors = []
    delivery.validate_requirement_joins(
        snapshot, mapping, lambda ok, text: errors.append(text) if not ok else None
    )
    if message is None:
        assert errors == []
    else:
        assert any(message in text for text in errors), errors
