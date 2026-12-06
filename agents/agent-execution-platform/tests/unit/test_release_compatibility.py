"""Compatibility bindings; record declarations never stand in for actual gates."""

import copy
import dataclasses
import hashlib
import importlib.util
import json
import os
import threading
from pathlib import Path

import pytest

from ai_support import release_compatibility, release_inventory
from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.release_manifest import VerifiedManifest

ROOT = Path(__file__).resolve().parents[2]


def module_at(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_fixtures = module_at(
    "compatibility_evidence_fixtures", Path(__file__).with_name("test_release_evidence.py")
)
payload_inputs = _fixtures.payload_inputs
evidence_inputs = _fixtures.inputs
_oracle = module_at(
    "compatibility_static_oracle",
    ROOT / "tools/design-validation/src/aep_design_validation/predicates/packaging_validation.py",
)


def digest(value):
    return hashlib.sha256(value).hexdigest()


def rewrite_manifest(arguments, manifest):
    arguments["raw_manifest"] = canonical_json(manifest)
    arguments["detached_signature"]["manifest_digest"] = digest(arguments["raw_manifest"])


def rewrite_record(arguments, record):
    arguments["raw_record"] = _oracle.compatibility_bytes(record)
    manifest = strict_json(arguments["raw_manifest"])
    manifest["compatibility_record"]["digest"] = digest(arguments["raw_record"])
    rewrite_manifest(arguments, manifest)


def bind_subject(arguments, manifest):
    """Rebind declared compatibility bytes after an intentional manifest edit."""
    record = strict_json(arguments["raw_record"])
    record["subject"] = _oracle.compatibility_subject(manifest)
    subject_digest = digest(_oracle.compatibility_bytes(record["subject"]))
    manifest["compatibility_record"]["subject_digest"] = subject_digest
    for check in record["checks"]:
        for reference in check["evidence_refs"]:
            reference["subject_digest"] = subject_digest
    rewrite_manifest(arguments, manifest)
    rewrite_record(arguments, record)


def history_input(raw):
    return dict(
        raw_manifest=raw,
        detached_signature={"manifest_digest": digest(raw)},
        public_key_pem=b"",
        bundle_bytes=b"",
    )


@pytest.fixture
def inputs(evidence_inputs):
    arguments = evidence_inputs
    manifest = strict_json(arguments["raw_manifest"])
    historical = copy.deepcopy(manifest)
    historical["release_id"] = "historical-fixture"
    historical["upgrade_edges"] = []
    historical_raw = canonical_json(historical)
    arguments["historical_manifest_inputs"] = {
        digest(historical_raw): history_input(historical_raw)
    }
    qualification_url = "https://example.invalid/qualification"
    manifest["upgrade_edges"] = [
        {
            "from_release_manifest_digest": digest(historical_raw),
            "from_data_version": 1,
            "to_data_version": 1,
            "ordered_unit_ids": ["fixture"],
            "migration_checksums": [],
            "retained_build_policy": "coexist",
            "compatible_build_manifest_digests": [],
            "rollback_policy": "binary_only",
            "qualification_ref": qualification_url,
        }
    ]
    subject = _oracle.compatibility_subject(manifest)
    subject_digest = digest(_oracle.compatibility_bytes(subject))
    qualification = ("opaque qualification for " + subject_digest).encode()
    qualification_digest = digest(qualification)
    (arguments["evidence_root"] / qualification_digest).write_bytes(qualification)
    arguments["evidence_paths"][qualification_digest] = qualification_digest
    acceptance = {"schema_version": 1, "tests": [{"id": "fixture-01"}, {"id": "fixture-02"}]}
    compatibility = {
        "schema_version": 1,
        "gates": [
            {"id": "Q-one", "acceptance_ids": ["fixture-01"]},
            {"id": "Q-two", "acceptance_ids": ["fixture-02"]},
        ],
    }
    arguments.update(
        acceptance_catalog_bytes=canonical_json(acceptance),
        compatibility_catalog_bytes=canonical_json(compatibility),
    )
    record = {
        "schema_version": 1,
        "record_id": "fixture-record",
        "scope": "public_artifact_compatibility",
        "subject": subject,
        "acceptance_catalog_digest": digest(arguments["acceptance_catalog_bytes"]),
        "compatibility_catalog_digest": digest(arguments["compatibility_catalog_bytes"]),
        "checks": [
            {
                "gate_id": "Q-one",
                "acceptance_ids": ["fixture-01"],
                "result": "artifact_pass",
                "applicability_basis": "Synthetic declaration only",
                "evidence_refs": [
                    {
                        "kind": "qualification",
                        "issuer": "release",
                        "url": qualification_url,
                        "digest": qualification_digest,
                        "subject_digest": subject_digest,
                    }
                ],
            },
            {
                "gate_id": "Q-two",
                "acceptance_ids": ["fixture-02"],
                "result": "deployment_required",
                "applicability_basis": "Target-dependent work remains",
                "evidence_refs": [],
            },
        ],
    }
    manifest["compatibility_record"] = {
        "record_id": record["record_id"],
        "url": "https://example.invalid/record",
        "digest": "0" * 64,
        "subject_digest": subject_digest,
    }
    rewrite_manifest(arguments, manifest)
    rewrite_record(arguments, record)
    return arguments


@pytest.fixture
def unit_inputs(inputs, monkeypatch):
    def unit_only_authentication(**arguments):
        ContractRegistry().validate("ReleaseManifest", strict_json(arguments["raw_manifest"]))
        return VerifiedManifest(
            manifest_bytes=arguments["raw_manifest"],
            manifest_sha256=digest(arguments["raw_manifest"]),
            release_id=strict_json(arguments["raw_manifest"])["release_id"],
            signer_identity=strict_json(arguments["raw_manifest"])["signer_identity"],
            public_key_spki_sha256="0" * 64,
            trust_policy_sha256=digest(canonical_json(arguments["trust_policy"])),
            detached_signature_sha256=digest(canonical_json(arguments["detached_signature"])),
            bundle_sha256=digest(arguments["bundle_bytes"]),
            verifier_sha256="0" * 64,
        )

    monkeypatch.setattr(release_inventory, "verify_release_manifest", unit_only_authentication)
    monkeypatch.setattr(release_compatibility, "verify_release_manifest", unit_only_authentication)
    return inputs


def static_errors(arguments):
    catalog = strict_json(arguments["compatibility_catalog_bytes"])
    # This oracle's legacy booleans are synthetic observations only, never runtime inputs.
    return _oracle.compatibility_errors(
        strict_json(arguments["raw_manifest"]),
        strict_json(arguments["raw_record"]),
        {"compatibility_record_available": True, "compatibility_evidence_verified": True},
        {row["id"]: row for row in catalog["gates"]},
        {
            key + "_digest": digest(arguments[key + "_bytes"])
            for key in ("acceptance_catalog", "compatibility_catalog")
        },
    )


def test_exact_record_binds_declared_results_without_qualifying_them(unit_inputs):
    before = copy.deepcopy(unit_inputs)
    result = release_compatibility.verify_release_compatibility(
        **unit_inputs, cancel_event=threading.Event()
    )
    assert unit_inputs == before
    assert static_errors(unit_inputs) == []
    assert result.record_sha256 == digest(unit_inputs["raw_record"])
    assert result.acceptance_catalog_sha256 == digest(unit_inputs["acceptance_catalog_bytes"])
    assert result.compatibility_catalog_sha256 == digest(unit_inputs["compatibility_catalog_bytes"])
    assert result.declared_results == (("Q-one", "artifact_pass"), ("Q-two", "deployment_required"))
    assert (
        result.evidence_authenticity_verified
        is result.compatibility_qualified
        is result.qualified_for_runtime
        is False
    )
    assert result.predecessor_manifests_verified is True
    assert tuple(item.manifest_sha256 for item in result.historical_manifests) == tuple(
        sorted(unit_inputs["historical_manifest_inputs"])
    )
    assert result.upgrade_edge_bytes == tuple(
        _oracle.compatibility_bytes(edge)
        for edge in strict_json(unit_inputs["raw_manifest"])["upgrade_edges"]
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.historical_manifests[0].release_id = "changed"
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.declared_results = ()


@pytest.mark.parametrize(
    "name", ["raw_record", "acceptance_catalog_bytes", "compatibility_catalog_bytes"]
)
@pytest.mark.parametrize("mutation", ["missing", "substitution", "wrong_type", "oversize"])
def test_exact_supplied_bytes_are_required(unit_inputs, name, mutation):
    if mutation == "missing":
        unit_inputs[name] = b""
    elif mutation == "substitution":
        unit_inputs[name] += b"\n"
    elif mutation == "wrong_type":
        unit_inputs[name] = {}
    else:
        unit_inputs[name] = b" " * (1024**2 + 1)
    with pytest.raises(ValueError, match="compatibility_"):
        release_compatibility.verify_release_compatibility(
            **unit_inputs, cancel_event=threading.Event()
        )


@pytest.mark.parametrize(
    "case,code",
    [
        ("identity", "PKG_COMPATIBILITY_ID"),
        ("subject", "PKG_COMPATIBILITY_SUBJECT"),
        ("duplicate_gate", "PKG_COMPATIBILITY_DUPLICATE_GATE"),
        ("missing_gate", "PKG_COMPATIBILITY_GATE_COVERAGE"),
        ("unknown_gate", "PKG_COMPATIBILITY_GATE_COVERAGE"),
        ("acceptance", "PKG_COMPATIBILITY_ACCEPTANCE_COVERAGE"),
        ("evidence_subject", "PKG_COMPATIBILITY_EVIDENCE_SUBJECT"),
        ("upgrade_ref", "PKG_UPGRADE_EVIDENCE_UNRESOLVED"),
    ],
)
def test_shared_binding_rules_agree_with_static_predicate(unit_inputs, case, code):
    record = strict_json(unit_inputs["raw_record"])
    if case == "identity":
        record["record_id"] = "wrong-record"
    elif case == "subject":
        record["subject"]["artifacts"][0]["source_commit"] = "f" * 40
    elif case == "duplicate_gate":
        record["checks"].append(copy.deepcopy(record["checks"][0]))
    elif case == "missing_gate":
        record["checks"].pop()
    elif case == "unknown_gate":
        record["checks"][0]["gate_id"] = "unknown"
    elif case == "acceptance":
        record["checks"][0]["acceptance_ids"] = ["fixture-02"]
    elif case == "evidence_subject":
        record["checks"][0]["evidence_refs"][0]["subject_digest"] = "0" * 64
    else:
        manifest = strict_json(unit_inputs["raw_manifest"])
        manifest["upgrade_edges"][0]["qualification_ref"] = "unresolved"
        rewrite_manifest(unit_inputs, manifest)
    rewrite_record(unit_inputs, record)
    assert code in static_errors(unit_inputs)
    with pytest.raises(ValueError, match="compatibility_"):
        release_compatibility.verify_release_compatibility(
            **unit_inputs, cancel_event=threading.Event()
        )


@pytest.mark.parametrize(
    "case", ["source", "predecessor", "rollback", "data_version", "dependency_order"]
)
def test_stale_composition_or_upgrade_policy_invalidates_subject(unit_inputs, case):
    manifest = strict_json(unit_inputs["raw_manifest"])
    if case == "source":
        manifest["artifacts"][0]["source_commit"] = "f" * 40
    elif case == "predecessor":
        manifest["upgrade_edges"][0]["from_release_manifest_digest"] = "1" * 64
    elif case == "rollback":
        manifest["upgrade_edges"][0]["rollback_policy"] = "forward_only"
    elif case == "data_version":
        manifest.update(minimum_supported_data_version=2, maximum_supported_data_version=2)
    else:
        manifest["upgrade_edges"][0]["ordered_unit_ids"].append("another-unit")
    rewrite_manifest(unit_inputs, manifest)
    with pytest.raises(ValueError, match="compatibility_subject"):
        release_compatibility.verify_release_compatibility(
            **unit_inputs, cancel_event=threading.Event()
        )


def test_location_only_mirror_preserves_subject_but_not_other_verification(unit_inputs):
    manifest = strict_json(unit_inputs["raw_manifest"])
    manifest["artifacts"][1]["repository"] = "https://mirror.example.invalid/wheel.whl"
    rewrite_manifest(unit_inputs, manifest)
    release_compatibility.verify_release_compatibility(
        **unit_inputs, cancel_event=threading.Event()
    )
    del unit_inputs["payload_paths"][manifest["artifacts"][1]["digest"]]
    with pytest.raises(ValueError, match="payload_missing"):
        release_compatibility.verify_release_compatibility(
            **unit_inputs, cancel_event=threading.Event()
        )


@pytest.mark.parametrize(
    "case", ["pretty", "ascii_escape", "float_subject", "duplicate_keys", "bad_result"]
)
def test_canonical_record_encoding_and_shapes(unit_inputs, case):
    record = strict_json(unit_inputs["raw_record"])
    record["checks"][0]["applicability_basis"] = "Unicode \u00e9"
    rewrite_record(unit_inputs, record)
    if case == "pretty":
        unit_inputs["raw_record"] = json.dumps(record, indent=2, ensure_ascii=False).encode()
    elif case == "ascii_escape":
        unit_inputs["raw_record"] = json.dumps(
            record, sort_keys=True, separators=(",", ":")
        ).encode()
    elif case == "float_subject":
        record["subject"]["minimum_supported_data_version"] = 1.0
        rewrite_record(unit_inputs, record)
    elif case == "duplicate_keys":
        unit_inputs["raw_record"] = unit_inputs["raw_record"].replace(
            b'{"acceptance_catalog_digest":', b'{"schema_version":1,"acceptance_catalog_digest":', 1
        )
    else:
        record["checks"][0]["result"] = "passed"
        rewrite_record(unit_inputs, record)
    manifest = strict_json(unit_inputs["raw_manifest"])
    manifest["compatibility_record"]["digest"] = digest(unit_inputs["raw_record"])
    rewrite_manifest(unit_inputs, manifest)
    with pytest.raises(ValueError):
        release_compatibility.verify_release_compatibility(
            **unit_inputs, cancel_event=threading.Event()
        )


@pytest.mark.parametrize(
    "case", ["missing", "substituted", "ambiguous_url", "excluded_without_evidence"]
)
def test_qualification_references_require_bytes_but_never_prove_claims(unit_inputs, case):
    record = strict_json(unit_inputs["raw_record"])
    row = record["checks"][0]["evidence_refs"][0]
    if case == "missing":
        del unit_inputs["evidence_paths"][row["digest"]]
    elif case == "substituted":
        (unit_inputs["evidence_root"] / row["digest"]).write_bytes(b"wrong")
    elif case == "ambiguous_url":
        other = copy.deepcopy(row)
        other["digest"] = "0" * 64
        record["checks"][0]["evidence_refs"].append(other)
        rewrite_record(unit_inputs, record)
    else:
        record["checks"][0].update(result="not_applicable", evidence_refs=[])
        rewrite_record(unit_inputs, record)
    with pytest.raises(ValueError):
        release_compatibility.verify_release_compatibility(
            **unit_inputs, cancel_event=threading.Event()
        )


def test_exclusion_declarations_remain_unqualified(unit_inputs):
    record = strict_json(unit_inputs["raw_record"])
    record["checks"][0]["result"] = "not_applicable"
    rewrite_record(unit_inputs, record)
    result = release_compatibility.verify_release_compatibility(
        **unit_inputs, cancel_event=threading.Event()
    )
    assert result.declared_results[0] == ("Q-one", "not_applicable")
    assert result.compatibility_qualified is False


def test_deployment_required_can_leave_qualification_evidence_open(unit_inputs):
    manifest = strict_json(unit_inputs["raw_manifest"])
    manifest["upgrade_edges"] = []
    unit_inputs["historical_manifest_inputs"] = {}
    record = strict_json(unit_inputs["raw_record"])
    record["subject"] = _oracle.compatibility_subject(manifest)
    manifest["compatibility_record"]["subject_digest"] = digest(
        _oracle.compatibility_bytes(record["subject"])
    )
    for check in record["checks"]:
        check.update(result="deployment_required", evidence_refs=[])
    rewrite_manifest(unit_inputs, manifest)
    rewrite_record(unit_inputs, record)
    result = release_compatibility.verify_release_compatibility(
        **unit_inputs, cancel_event=threading.Event()
    )
    assert result.qualification_evidence_digests == ()
    assert result.historical_manifests == result.upgrade_edge_bytes == ()
    assert result.predecessor_manifests_verified is False
    assert result.compatibility_qualified is result.qualified_for_runtime is False


@pytest.mark.parametrize(
    "case", ["duplicate_acceptance", "duplicate_gate", "unknown_acceptance", "malformed"]
)
def test_catalog_projections_are_bounded_unique_and_closed(unit_inputs, case):
    acceptance = strict_json(unit_inputs["acceptance_catalog_bytes"])
    compatibility = strict_json(unit_inputs["compatibility_catalog_bytes"])
    if case == "duplicate_acceptance":
        acceptance["tests"].append(copy.deepcopy(acceptance["tests"][0]))
    elif case == "duplicate_gate":
        compatibility["gates"].append(copy.deepcopy(compatibility["gates"][0]))
    elif case == "unknown_acceptance":
        compatibility["gates"][0]["acceptance_ids"] = ["unknown"]
    else:
        compatibility["gates"] = {}
    unit_inputs.update(
        acceptance_catalog_bytes=canonical_json(acceptance),
        compatibility_catalog_bytes=canonical_json(compatibility),
    )
    record = strict_json(unit_inputs["raw_record"])
    for name in ("acceptance_catalog", "compatibility_catalog"):
        record[name + "_digest"] = digest(unit_inputs[name + "_bytes"])
    rewrite_record(unit_inputs, record)
    with pytest.raises(ValueError, match="compatibility_catalog_"):
        release_compatibility.verify_release_compatibility(
            **unit_inputs, cancel_event=threading.Event()
        )


def test_authentication_cannot_be_replaced_with_pass_booleans(inputs):
    with pytest.raises(ValueError, match="release_schema"):
        release_compatibility.verify_release_compatibility(**inputs, cancel_event=threading.Event())
    with pytest.raises(TypeError):
        release_compatibility.verify_release_compatibility(
            compatibility_evidence_verified=True, **inputs, cancel_event=threading.Event()
        )


def replace_history(arguments, mutate):
    old, supplied = next(iter(arguments["historical_manifest_inputs"].items()))
    historical = strict_json(supplied["raw_manifest"])
    mutate(historical)
    raw = canonical_json(historical)
    identity = digest(raw)
    arguments["historical_manifest_inputs"] = {identity: history_input(raw)}
    manifest = strict_json(arguments["raw_manifest"])
    for edge in manifest["upgrade_edges"]:
        if edge["from_release_manifest_digest"] == old:
            edge["from_release_manifest_digest"] = identity
        edge["compatible_build_manifest_digests"] = [
            identity if value == old else value
            for value in edge["compatible_build_manifest_digests"]
        ]
    bind_subject(arguments, manifest)
    return identity


@pytest.mark.parametrize("case", ["missing", "extra", "empty_edges"])
def test_history_set_is_exact_not_an_optional_catalog(unit_inputs, case):
    if case == "missing":
        unit_inputs["historical_manifest_inputs"] = {}
    elif case == "extra":
        raw = next(iter(unit_inputs["historical_manifest_inputs"].values()))["raw_manifest"] + b"\n"
        unit_inputs["historical_manifest_inputs"][digest(raw)] = history_input(raw)
    else:
        manifest = strict_json(unit_inputs["raw_manifest"])
        manifest["upgrade_edges"] = []
        bind_subject(unit_inputs, manifest)
    with pytest.raises(ValueError, match="compatibility_history_set"):
        release_compatibility.verify_release_compatibility(
            **unit_inputs, cancel_event=threading.Event()
        )


def test_shared_histories_are_verified_once_sorted_and_not_recursed(unit_inputs, monkeypatch):
    manifest = strict_json(unit_inputs["raw_manifest"])
    original_edge = copy.deepcopy(manifest["upgrade_edges"][0])
    identity = replace_history(
        unit_inputs,
        lambda old: old.update(
            minimum_supported_data_version=1,
            maximum_supported_data_version=3,
            upgrade_edges=[original_edge],
        ),
    )
    manifest = strict_json(unit_inputs["raw_manifest"])
    manifest["maximum_supported_data_version"] = 3
    second = copy.deepcopy(manifest["upgrade_edges"][0])
    second.update(
        from_data_version=2, to_data_version=3, compatible_build_manifest_digests=[identity]
    )
    manifest["upgrade_edges"].append(second)
    bind_subject(unit_inputs, manifest)
    verifier, calls = release_compatibility.verify_release_manifest, []

    def observe(**values):
        calls.append(digest(values["raw_manifest"]))
        return verifier(**values)

    monkeypatch.setattr(release_compatibility, "verify_release_manifest", observe)
    result = release_compatibility.verify_release_compatibility(
        **unit_inputs, cancel_event=threading.Event()
    )
    assert calls == [identity]
    assert len(result.upgrade_edge_bytes) == 2
    assert result.predecessor_manifests_verified is True


@pytest.mark.parametrize(
    "case", ["duplicate", "source", "current_target", "decrease", "binary", "retained"]
)
def test_authenticated_history_version_joins(unit_inputs, case):
    identity = replace_history(
        unit_inputs,
        lambda old: old.update(
            minimum_supported_data_version=2,
            maximum_supported_data_version=3,
        ),
    )
    manifest = strict_json(unit_inputs["raw_manifest"])
    manifest.update(minimum_supported_data_version=2, maximum_supported_data_version=4)
    edge = manifest["upgrade_edges"][0]
    edge.update(from_data_version=2, to_data_version=3)
    if case == "duplicate":
        second = copy.deepcopy(edge)
        second["to_data_version"] = 2
        manifest["upgrade_edges"].append(second)
    elif case == "source":
        edge["from_data_version"] = 1
    elif case == "current_target":
        edge.update(to_data_version=5, rollback_policy="forward_only")
    elif case == "decrease":
        edge.update(from_data_version=3, to_data_version=2)
    elif case == "binary":
        edge["to_data_version"] = 4
    else:
        edge.update(
            to_data_version=4,
            rollback_policy="forward_only",
            compatible_build_manifest_digests=[identity],
        )
    bind_subject(unit_inputs, manifest)
    code = "edge_identity" if case == "duplicate" else "interval"
    with pytest.raises(ValueError, match="compatibility_history_" + code):
        release_compatibility.verify_release_compatibility(
            **unit_inputs, cancel_event=threading.Event()
        )


def test_forward_only_does_not_invent_binary_rollback_support(unit_inputs):
    replace_history(
        unit_inputs,
        lambda old: old.update(
            minimum_supported_data_version=1,
            maximum_supported_data_version=1,
        ),
    )
    manifest = strict_json(unit_inputs["raw_manifest"])
    manifest["maximum_supported_data_version"] = 2
    manifest["upgrade_edges"][0].update(to_data_version=2, rollback_policy="forward_only")
    bind_subject(unit_inputs, manifest)
    result = release_compatibility.verify_release_compatibility(
        **unit_inputs, cancel_event=threading.Event()
    )
    assert result.predecessor_manifests_verified is True
    assert result.compatibility_qualified is result.qualified_for_runtime is False


@pytest.mark.parametrize("value", [True, False, 1.0, 0, -1, 2**53, "1"])
@pytest.mark.parametrize(
    "field",
    [
        "minimum_supported_data_version",
        "maximum_supported_data_version",
        "from_data_version",
        "to_data_version",
    ],
)
def test_exact_version_guard_at_consumption(unit_inputs, value, field):
    # Direct guard control also covers values the public schema rejects earlier.
    manifest = strict_json(unit_inputs["raw_manifest"])
    target = manifest if "supported" in field else manifest["upgrade_edges"][0]
    target[field] = value
    with pytest.raises(ValueError, match="compatibility_history_version"):
        release_compatibility._verify_histories(
            manifest,
            digest(unit_inputs["raw_manifest"]),
            unit_inputs["historical_manifest_inputs"],
            unit_inputs["trust_policy"],
            Path("unused"),
            cancel_event=threading.Event(),
        )


def test_current_digest_cannot_be_selected_as_history(unit_inputs):
    manifest = strict_json(unit_inputs["raw_manifest"])
    selected = manifest["upgrade_edges"][0]["from_release_manifest_digest"]
    # A synthetic verified identity exercises the guard, without claiming a SHA fixed point.
    with pytest.raises(ValueError, match="compatibility_history_self_reference"):
        release_compatibility._verify_histories(
            manifest,
            selected,
            unit_inputs["historical_manifest_inputs"],
            unit_inputs["trust_policy"],
            Path("unused"),
            cancel_event=threading.Event(),
        )


@pytest.mark.parametrize(
    "case",
    [
        "custom_mapping",
        "custom_entry",
        "custom_bytes",
        "key_case",
        "key_short",
        "extra_field",
        "per_history_policy",
        "verified_record",
        "digest",
        "count",
    ],
)
def test_invalid_history_inputs_reject_before_authentication(inputs, monkeypatch, case):
    class Mapping(dict):
        pass

    class Bytes(bytes):
        pass

    histories = inputs["historical_manifest_inputs"]
    identity, row = next(iter(histories.items()))
    if case == "custom_mapping":
        inputs["historical_manifest_inputs"] = Mapping(histories)
    elif case == "custom_entry":
        histories[identity] = Mapping(row)
    elif case == "custom_bytes":
        row["raw_manifest"] = Bytes(row["raw_manifest"])
    elif case in {"key_case", "key_short"}:
        histories[identity.upper() if case == "key_case" else identity[:-1]] = histories.pop(
            identity
        )
    elif case in {"extra_field", "per_history_policy", "verified_record"}:
        row[
            {
                "extra_field": "unknown",
                "per_history_policy": "trust_policy",
                "verified_record": "verified_manifest",
            }[case]
        ] = {}
    elif case == "digest":
        row["raw_manifest"] += b"\n"
    else:
        inputs["historical_manifest_inputs"] = {f"{index:064x}": row for index in range(33)}
    monkeypatch.setattr(
        release_compatibility,
        "verify_release_evidence",
        lambda **unused: pytest.fail("authentication started before input bounds"),
    )
    with pytest.raises(ValueError, match="compatibility_"):
        release_compatibility.verify_release_compatibility(**inputs, cancel_event=threading.Event())


@pytest.mark.parametrize("extra_fields", [1, 10000])
def test_history_entry_count_rejects_before_key_set_or_verification(
    inputs, monkeypatch, extra_fields
):
    import builtins

    supplied = next(iter(inputs["historical_manifest_inputs"].values()))
    supplied.update({f"extra-{index}": None for index in range(extra_fields)})

    def forbidden_set(_):
        pytest.fail("historical entry keys traversed before the exact field-count check")

    def bounded_any(values):
        if "field" in values.gi_code.co_varnames:
            pytest.fail("historical entry key iteration reached before the exact field-count check")
        return builtins.any(values)

    monkeypatch.setattr(release_compatibility, "any", bounded_any, raising=False)
    monkeypatch.setattr(release_compatibility, "set", forbidden_set, raising=False)
    monkeypatch.setattr(
        release_compatibility,
        "verify_release_evidence",
        lambda **unused: pytest.fail("verification reached for oversized entry"),
    )
    with pytest.raises(ValueError, match="compatibility_history_inputs"):
        release_compatibility.verify_release_compatibility(**inputs, cancel_event=threading.Event())


@pytest.mark.parametrize(
    "name,limit",
    [("raw_manifest", 1024**2), ("bundle_bytes", 1024**2), ("public_key_pem", 16 * 1024)],
)
@pytest.mark.parametrize("history", [False, True])
def test_byte_limits_apply_before_subprocess(inputs, monkeypatch, name, limit, history):
    target = next(iter(inputs["historical_manifest_inputs"].values())) if history else inputs
    target[name] = b"x" * (limit + 1)
    monkeypatch.setattr(
        release_compatibility,
        "verify_release_evidence",
        lambda **unused: pytest.fail("authentication started before byte bounds"),
    )
    with pytest.raises(ValueError, match="compatibility_input_bytes"):
        release_compatibility.verify_release_compatibility(**inputs, cancel_event=threading.Event())
    assert release_compatibility._input_bytes(b"x" * limit, limit) == b"x" * limit


@pytest.mark.parametrize(
    "name,history,limit",
    [
        ("detached_signature", False, 16 * 1024),
        ("detached_signature", True, 16 * 1024),
        ("trust_policy", False, 1024**2),
    ],
)
def test_document_serialized_size_limits(inputs, monkeypatch, name, history, limit):
    target = next(iter(inputs["historical_manifest_inputs"].values())) if history else inputs
    target[name] = {"v": "x" * (limit - 7)}
    _, encoded = release_compatibility._document(target[name], limit + 1)
    assert len(encoded) == limit + 1
    monkeypatch.setattr(
        release_compatibility,
        "verify_release_evidence",
        lambda **unused: pytest.fail("authentication started before JSON bounds"),
    )
    with pytest.raises(ValueError, match="compatibility_input_json"):
        release_compatibility.verify_release_compatibility(**inputs, cancel_event=threading.Event())
    exact = {"v": "x" * (limit - 8)}
    assert len(release_compatibility._document(exact, limit)[1]) == limit


@pytest.mark.parametrize(
    "case",
    [
        "depth",
        "nodes",
        "custom_dict",
        "custom_list",
        "custom_str",
        "custom_key",
        "cycle",
        "nonfinite",
        "surrogate",
        "unsafe_integer",
    ],
)
def test_concrete_json_is_bounded_before_copy(case):
    class Mapping(dict):
        pass

    class Sequence(list):
        pass

    class Text(str):
        pass

    value = {"v": None}
    if case == "depth":
        for _ in range(32):
            value = {"v": value}
    elif case == "nodes":
        value = {"v": [None] * 100000}
    elif case == "custom_dict":
        value["v"] = Mapping()
    elif case == "custom_list":
        value["v"] = Sequence()
    elif case == "custom_str":
        value["v"] = Text("text")
    elif case == "custom_key":
        value = {Text("v"): None}
    elif case == "cycle":
        value["v"] = value
    elif case == "nonfinite":
        value["v"] = float("nan")
    elif case == "surrogate":
        value["v"] = "\ud800"
    else:
        value["v"] = 2**100000
    with pytest.raises(ValueError, match="compatibility_input_json"):
        release_compatibility._document(value, 1024**2)


def test_json_boundary_is_inclusive_and_detached():
    value = {"v": [None] * 99997}  # root + key + list + 99,997 values.
    detached, _ = release_compatibility._document(value, 1024**2)
    assert detached == value and detached is not value and detached["v"] is not value["v"]
    nested = None
    for _ in range(32):
        nested = {"v": nested}
    assert release_compatibility._document(nested, 1024**2)[0] == nested


def test_history_aggregate_and_distinct_count_bounds():
    values = {}
    for index in range(8):
        raw = index.to_bytes(1) + b"x" * (1024**2 - 1)
        values[digest(raw)] = dict(
            raw_manifest=raw, bundle_bytes=b"x" * 1024**2, public_key_pem=b"", detached_signature={}
        )
    # Eight pairs reach 16 MiB before the mandatory signature JSON is counted.
    with pytest.raises(ValueError, match="compatibility_history_bytes"):
        release_compatibility._historical_inputs(values, cancel_event=threading.Event())
    values = {digest(bytes([index])): history_input(bytes([index])) for index in range(32)}
    assert (
        len(release_compatibility._historical_inputs(values, cancel_event=threading.Event())) == 32
    )


def test_snapshot_precedes_all_verification_and_inputs_cannot_rewrite_result(
    unit_inputs, monkeypatch
):
    event = threading.Event()
    original = copy.deepcopy(unit_inputs)
    evidence_verifier = release_compatibility.verify_release_evidence
    history_verifier = release_compatibility.verify_release_manifest
    captured = []

    def current(**values):
        captured.append(values["trust_policy"])
        unit_inputs["trust_policy"]["caller_mutation"] = True
        unit_inputs["detached_signature"]["manifest_digest"] = "f" * 64
        supplied = next(iter(unit_inputs["historical_manifest_inputs"].values()))
        supplied["detached_signature"]["manifest_digest"] = "f" * 64
        supplied["raw_manifest"] = b"replaced"
        return evidence_verifier(**values)

    def history(**values):
        assert values["trust_policy"] is captured[0]
        assert values["trust_policy"] == original["trust_policy"]
        assert values == {
            **next(iter(original["historical_manifest_inputs"].values())),
            "trust_policy": original["trust_policy"],
            "cosign_executable": original["cosign_executable"],
            "cancel_event": event,
        }
        return history_verifier(**values)

    monkeypatch.setattr(release_compatibility, "verify_release_evidence", current)
    monkeypatch.setattr(release_compatibility, "verify_release_manifest", history)
    result = release_compatibility.verify_release_compatibility(**unit_inputs, cancel_event=event)
    assert (
        result.historical_manifests[0].manifest_bytes
        == next(iter(original["historical_manifest_inputs"].values()))["raw_manifest"]
    )


def test_native_authenticated_record_and_qualification_byte_binding(inputs):
    """Actual signature composition; synthetic qualification declarations remain false."""
    import base64
    import platform
    import secrets
    import subprocess
    import tempfile

    from cryptography.hazmat.primitives import serialization

    executable = os.environ.get("AEP_COSIGN_EXECUTABLE")
    if not executable:
        pytest.skip("Set AEP_COSIGN_EXECUTABLE for native compatibility composition")
    expected = {
        ("Darwin", "arm64"): "0ce6045c42e9f21427b3a8b70d54b130ca35cdd88a38358cc303fc6fec7366ba",
        ("Linux", "x86_64"): "318a99ade4156a0c4113aa983b46c0a0830fa7896a096c63121ee47b610a94c6",
    }.get((platform.system(), platform.machine()))
    tool_bytes = Path(executable).read_bytes()
    assert digest(tool_bytes) == expected
    old, historical = next(iter(inputs["historical_manifest_inputs"].items()))
    historical["raw_manifest"] += b"\n"
    identity = digest(historical["raw_manifest"])
    inputs["historical_manifest_inputs"] = {identity: historical}
    manifest = strict_json(inputs["raw_manifest"])
    assert manifest["upgrade_edges"][0]["from_release_manifest_digest"] == old
    manifest["upgrade_edges"][0]["from_release_manifest_digest"] = identity
    bind_subject(inputs, manifest)
    inputs["raw_manifest"] = json.dumps(strict_json(inputs["raw_manifest"]), indent=2).encode()
    originals = (inputs["raw_manifest"], historical["raw_manifest"])
    trusted = []
    with tempfile.TemporaryDirectory(prefix="aep-compatibility-signing-") as directory:
        root = Path(directory)
        tool = root / "cosign"
        tool.write_bytes(tool_bytes)
        tool.chmod(0o500)
        environment = {
            "HOME": str(root),
            "TMPDIR": str(root),
            "PATH": "/usr/bin:/bin",
            "COSIGN_PASSWORD": secrets.token_urlsafe(32),
        }

        def sign(*command):
            subprocess.run(
                [str(tool), *command],
                cwd=root,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
                check=True,
            )

        try:
            config = root / "signing-config.json"
            config.write_text(
                json.dumps(
                    {
                        "mediaType": "application/vnd.dev.sigstore.signingconfig.v0.2+json",
                        "rekorTlogConfig": {},
                        "tsaConfig": {},
                    }
                )
            )
            config.chmod(0o600)
            for index, target in enumerate((inputs, historical)):
                prefix = root / f"signer-{index}"
                sign("generate-key-pair", "--output-key-prefix", str(prefix))
                assert prefix.with_suffix(".key").stat().st_mode & 0o077 == 0
                source = root / "manifest.json"
                source.write_bytes(target["raw_manifest"])
                source.chmod(0o600)
                sign(
                    "sign-blob",
                    "--key",
                    str(prefix.with_suffix(".key")),
                    "--signing-config",
                    str(config),
                    "--bundle",
                    str(root / "bundle.json"),
                    "--yes",
                    str(source),
                )
                public_pem = prefix.with_suffix(".pub").read_bytes()
                public_der = serialization.load_pem_public_key(public_pem).public_bytes(
                    serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
                )
                bundle = (root / "bundle.json").read_bytes()
                signer = strict_json(target["raw_manifest"])["signer_identity"]
                trusted.append({"signer_identity": signer, "public_key_digest": digest(public_der)})
                target.update(
                    public_key_pem=public_pem,
                    bundle_bytes=bundle,
                    detached_signature={
                        "manifest_digest": digest(target["raw_manifest"]),
                        "bundle_digest": digest(bundle),
                        "signer_identity": signer,
                        "bundle_url": "https://example.invalid/bundle",
                    },
                )
        finally:
            environment.clear()
    assert not root.exists()
    inputs.update(cosign_executable=Path(executable), trust_policy={"trusted_keys": trusted})
    result = release_compatibility.verify_release_compatibility(
        **inputs, cancel_event=threading.Event()
    )
    assert result.predecessor_manifests_verified is True
    assert result.evidence.artifacts.inventory.manifest.manifest_bytes == originals[0]
    assert result.historical_manifests[0].manifest_bytes == originals[1]
    assert result.historical_manifests[0].public_key_spki_sha256 == trusted[1]["public_key_digest"]
    assert trusted[0]["public_key_digest"] != trusted[1]["public_key_digest"]
    assert result.compatibility_qualified is result.qualified_for_runtime is False
    wrong_trust = copy.deepcopy(inputs)
    wrong_trust["trust_policy"]["trusted_keys"] = trusted[:1]
    with pytest.raises(ValueError, match="release_trust_policy"):
        release_compatibility.verify_release_compatibility(
            **wrong_trust, cancel_event=threading.Event()
        )
    wrong_digest = copy.deepcopy(inputs)
    wrong_digest["historical_manifest_inputs"][identity]["raw_manifest"] += b"\n"
    with pytest.raises(ValueError, match="compatibility_history_digest"):
        release_compatibility.verify_release_compatibility(
            **wrong_digest, cancel_event=threading.Event()
        )
    wrong_signature = copy.deepcopy(inputs)
    target = wrong_signature["historical_manifest_inputs"][identity]
    changed_bundle = strict_json(target["bundle_bytes"])
    signature = bytearray(base64.b64decode(changed_bundle["messageSignature"]["signature"]))
    signature[-1] ^= 1
    changed_bundle["messageSignature"]["signature"] = base64.b64encode(signature).decode()
    target["bundle_bytes"] = canonical_json(changed_bundle)
    target["detached_signature"]["bundle_digest"] = digest(target["bundle_bytes"])
    with pytest.raises(ValueError, match="release_signature$"):
        release_compatibility.verify_release_compatibility(
            **wrong_signature, cancel_event=threading.Event()
        )
    (inputs["evidence_root"] / result.qualification_evidence_digests[0]).write_bytes(
        b"substituted qualification bytes"
    )
    with pytest.raises(ValueError, match="payload_digest"):
        release_compatibility.verify_release_compatibility(**inputs, cancel_event=threading.Event())


def test_history_cancellation_stops_before_next_signature_and_preserves_inputs(
    unit_inputs, monkeypatch
):
    event = threading.Event()
    original = next(iter(unit_inputs["historical_manifest_inputs"].values()))["raw_manifest"]
    second = strict_json(original)
    second["release_id"] = "second-history"
    raw = canonical_json(second)
    identity = digest(raw)
    unit_inputs["historical_manifest_inputs"][identity] = history_input(raw)
    manifest = strict_json(unit_inputs["raw_manifest"])
    manifest["upgrade_edges"][0]["compatible_build_manifest_digests"] = [identity]
    bind_subject(unit_inputs, manifest)
    before = copy.deepcopy(unit_inputs)
    verifier = release_compatibility.verify_release_manifest
    calls = []

    def observe(**values):
        assert values["cancel_event"] is event
        calls.append(digest(values["raw_manifest"]))
        result = verifier(**values)
        event.set()
        return result

    monkeypatch.setattr(release_compatibility, "verify_release_manifest", observe)
    with pytest.raises(RuntimeError, match="verification_cancelled"):
        release_compatibility.verify_release_compatibility(**unit_inputs, cancel_event=event)
    assert calls == sorted(unit_inputs["historical_manifest_inputs"])[:1]
    assert unit_inputs == before
