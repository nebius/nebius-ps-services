"""Inert Knowledge identity, byte custody and cross-record substitution controls."""

import base64
import hashlib
import json
from dataclasses import FrozenInstanceError, replace
from pathlib import Path

import pytest

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.knowledge import records as k

ROOT = Path(__file__).resolve().parents[2]
STAMP = "2026-12-12T12:00:00.000000Z"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


@pytest.fixture(params=["docs/contracts", "src/ai_support/data"])
def registry(request):
    return ContractRegistry(ROOT / request.param)


def documents():
    source = {
        "source_profile_id": "source-example",
        "connection_id": "connection-example",
        "provider": "markdown",
        "allowed_corpora": ["corpus-example"],
        "acquisition_identity_binding_id": "acquisition-distinct-from-identity",
        "entitlement_resolver_id": "resolver-example",
        "capability_manifest_digest": "a" * 64,
        "max_acl_age_seconds": 3600,
        "content_freshness_seconds": 3600,
        "retention_days": 30,
        "include_children": False,
        "deletion_proof_profile_id": "deletion-example",
        "parser_profile_id": "parser-example",
        "chunker_profile_id": "chunker-example",
        "classification": "restricted-example",
        "application_project_id": "project-example",
        "tenant_id": "tenant-example",
    }
    connection = {
        "connection_id": "connection-example",
        "tenant_id": "tenant-example",
        "environment_id": "environment-example",
        "target": {"kind": "provider_api", "definition_id": "target-example"},
        "integration_profile_id": "integration-example",
        "identity_id": "identity-example",
        "authentication_profile_id": "authentication-example",
        "auth_profile": "service_api_key",
        "destination_binding_id": "destination-example",
        "approved_configuration_digest": None,
        "generation": 1,
        "authorization_generation": 1,
        "credential_generation": None,
        "credential_ref": None,
        "state": "reserved",
        "granted_scopes": [],
        "verified_subject": None,
        "verified_provider_tenant": None,
        "expires_at": None,
        "last_verified_at": None,
        "refresh_supported": False,
        "upstream_revocation": "not_requested",
        "blocking_codes": [],
        "application_project_id": "project-example",
        "workload_identity_binding_id": None,
        "owner_scope": "project",
        "smtp_profile": None,
    }
    identity = {
        "identity_id": "identity-example",
        "tenant_id": "tenant-example",
        "environment_id": "environment-example",
        "service": "approved-import-example",
        "display_name": "Example identity",
        "principal_kind": "provider_account",
        "owner_ref": "provider-owner-distinct-from-corpus-owner",
        "entra_identity_ref": None,
        "provider_subject": "subject-example",
        "provider_tenant": "provider-realm-example",
        "approved_resources": [],
        "approved_permissions": [],
        "approval_evidence_ref": "approval-example",
        "review_due_at": "2026-12-13T12:00:00.000000Z",
        "generation": 1,
        "verification_state": "unverified",
        "intent_digest": "b" * 64,
        "application_project_id": "project-example",
        "owner_scope": "project",
    }
    return source, connection, identity


def reference(object_id, raw):
    return k.KnowledgeEvidenceReference(
        issuer_id="issuer-example",
        domain="application",
        tenant_id="tenant-example",
        application_project_id="project-example",
        object_id=object_id,
        revision_id="opaque-owner-revision",
        content_digest=sha(raw),
        authorization_dependency_id="dependency-example",
        authorization_epoch=0,
        recorded_from_seq=1,
        recovery_generation="opaque-owner-recovery-generation",
    )


def source_record(docs=None):
    profile, connection, identity = documents() if docs is None else docs
    raw = [canonical_json(value) for value in (profile, connection, identity)]
    return k.KnowledgeSourceRecord(
        tenant_id="tenant-example",
        application_project_id="project-example",
        corpus_id="corpus-example",
        owner_principal_id="corpus-owner-example",
        source_profile_bytes=raw[0],
        source_profile_reference=reference(profile["source_profile_id"], raw[0]),
        connection_bytes=raw[1],
        connection_reference=reference(connection["connection_id"], raw[1]),
        integration_identity_bytes=raw[2],
        integration_identity_reference=reference(identity["identity_id"], raw[2]),
    )


def records(registry, payload=b"# Example\r\nOriginal bytes\n"):
    source = source_record()
    acl = k.KnowledgeAclRecord(
        tenant_id=source.tenant_id,
        application_project_id=source.application_project_id,
        source_record_sha256=sha(k.encode_knowledge_record(source, registry=registry)),
        corpus_id=source.corpus_id,
        object_id="object-example",
        owner_principal_id=source.owner_principal_id,
        acl_revision=1,
        allow_principal_ids=("reader-example",),
        checked_at=STAMP,
        owner_reaffirmed_at=STAMP,
        expires_at="2026-12-12T13:00:00.000000Z",
        scope_denial_epoch=0,
        object_denial_epoch=0,
        recovery_generation=1,
    )
    capture = k.KnowledgeCaptureRecord(
        tenant_id=source.tenant_id,
        application_project_id=source.application_project_id,
        source_record_sha256=acl.source_record_sha256,
        corpus_id=source.corpus_id,
        object_id=acl.object_id,
        revision=1,
        capture_generation=1,
        acl_record_sha256=sha(k.encode_knowledge_record(acl, registry=registry)),
        source_created_at=None,
        source_modified_at=None,
        captured_at=STAMP,
        metadata_bytes=canonical_json(
            {"title": "Example", "media_type": "text/markdown; charset=utf-8"}
        ),
        payload_bytes=payload,
    )
    return source, acl, capture


def rejected(call):
    with pytest.raises(ValueError, match="^knowledge_record_input$"):
        call()


def test_round_trip_exact_records_and_static_relationships(registry):
    values = records(registry)
    assert k.validate_markdown_record_set(*values, registry=registry) is None
    for value in values:
        raw = k.encode_knowledge_record(value, registry=registry)
        decoded = k.decode_knowledge_record(value.kind, raw, registry=registry)
        assert type(decoded) is type(value) and decoded == value
        assert k.encode_knowledge_record(decoded, registry=registry) == raw
        assert "tenant-example" not in repr(decoded)
        assert not hasattr(decoded, "authority_granted")
        with pytest.raises(FrozenInstanceError):
            decoded.tenant_id = "changed"


@pytest.mark.parametrize("index", range(3))
def test_closed_wire_fields_and_kind_substitution(registry, index):
    value = records(registry)[index]
    wire = json.loads(k.encode_knowledge_record(value, registry=registry))
    for field in wire:
        missing = {key: member for key, member in wire.items() if key != field}
        rejected(
            lambda missing=missing: k.decode_knowledge_record(
                value.kind, canonical_json(missing), registry=registry
            )
        )
    rejected(
        lambda: k.decode_knowledge_record(
            value.kind, canonical_json({**wire, "authority_granted": True}), registry=registry
        )
    )
    wrong_kind = ("markdown-source", "markdown-object-acl", "markdown-capture")[(index + 1) % 3]
    rejected(lambda: k.decode_knowledge_record(wrong_kind, canonical_json(wire), registry=registry))


@pytest.mark.parametrize(
    "field,value",
    [
        ("tenant_id", "other-tenant"),
        ("application_project_id", "other-project"),
        ("object_id", "other-object"),
        ("content_digest", "c" * 64),
        ("domain", "knowledge"),
        ("authorization_epoch", True),
    ],
)
def test_source_reference_substitution_is_rejected(registry, field, value):
    source = source_record()
    bad = replace(
        source, source_profile_reference=replace(source.source_profile_reference, **{field: value})
    )
    rejected(lambda: k.encode_knowledge_record(bad, registry=registry))


@pytest.mark.parametrize(
    "index,field,value",
    [
        (0, "tenant_id", "other"),
        (1, "application_project_id", "other"),
        (0, "connection_id", "other"),
        (1, "identity_id", None),
        (1, "identity_id", "other"),
        (2, "environment_id", "other"),
        (0, "allowed_corpora", ["other"]),
        (0, "allowed_corpora", []),
        (0, "allowed_corpora", ["corpus-example"] * 2),
        (0, "allowed_corpora", ["corpus-example"] + [str(i) for i in range(16)]),
        (0, "include_children", True),
        (0, "provider", "github"),
        (1, "owner_scope", "tenant"),
        (2, "owner_scope", "tenant"),
        (0, "max_acl_age_seconds", True),
    ],
)
def test_constructed_source_still_checks_canonical_snapshots(registry, index, field, value):
    docs = documents()
    docs[index][field] = value
    bad = source_record(docs)
    rejected(lambda: k.encode_knowledge_record(bad, registry=registry))


@pytest.mark.parametrize(
    "index,field,value",
    [
        (1, "source_record_sha256", "d" * 64),
        (2, "source_record_sha256", "d" * 64),
        (2, "acl_record_sha256", "d" * 64),
        (1, "owner_principal_id", "other"),
        (2, "object_id", "other"),
        (1, "corpus_id", "other"),
        (2, "application_project_id", "other"),
        (2, "tenant_id", "other"),
    ],
)
def test_record_set_rejects_valid_but_mismatched_records(registry, index, field, value):
    values = list(records(registry))
    values[index] = replace(values[index], **{field: value})
    k.encode_knowledge_record(values[index], registry=registry)
    rejected(lambda: k.validate_markdown_record_set(*values, registry=registry))


def test_matching_ids_do_not_allow_swapped_original_bytes(registry):
    source, acl, capture = records(registry)
    changed = replace(source, owner_principal_id="changed-owner")
    rejected(lambda: k.validate_markdown_record_set(changed, acl, capture, registry=registry))
    acl2 = replace(acl, allow_principal_ids=())
    rejected(lambda: k.validate_markdown_record_set(source, acl2, capture, registry=registry))


@pytest.mark.parametrize(
    "readers", [("x", "x"), ("z", "a"), tuple(str(i) for i in range(65)), ["a"]]
)
def test_acl_principals_must_be_exact_sorted_bounded_tuple(registry, readers):
    acl = replace(records(registry)[1], allow_principal_ids=readers)
    rejected(lambda: k.encode_knowledge_record(acl, registry=registry))


def test_empty_reader_set_grants_no_implicit_owner_and_is_inert(registry):
    source, acl, capture = records(registry)
    acl = replace(acl, allow_principal_ids=())
    capture = replace(
        capture, acl_record_sha256=sha(k.encode_knowledge_record(acl, registry=registry))
    )
    assert k.validate_markdown_record_set(source, acl, capture, registry=registry) is None
    assert acl.allow_principal_ids == ()


@pytest.mark.parametrize(
    "field,value",
    [
        ("checked_at", "2026-12-12T11:59:59.000000Z"),
        ("expires_at", STAMP),
        ("expires_at", "2026-12-13T12:00:00.000001Z"),
        ("expires_at", "2026-12-12T13:00:00Z"),
        ("expires_at", "2026-12-12T13:00:00.000000+00:00"),
        ("checked_at", "2026-02-30T12:00:00.000000Z"),
        ("checked_at", STAMP + "\n"),
    ],
)
def test_declared_clock_intervals_and_exact_spelling(registry, field, value):
    acl = replace(records(registry)[1], **{field: value})
    rejected(lambda: k.encode_knowledge_record(acl, registry=registry))


def test_source_acl_age_bound_is_a_relational_check(registry):
    source, acl, capture = records(registry)
    acl = replace(acl, expires_at="2026-12-12T13:00:00.000001Z")
    capture = replace(
        capture, acl_record_sha256=sha(k.encode_knowledge_record(acl, registry=registry))
    )
    rejected(lambda: k.validate_markdown_record_set(source, acl, capture, registry=registry))


@pytest.mark.parametrize(
    "field,value",
    [
        ("acl_revision", True),
        ("acl_revision", 0),
        ("recovery_generation", 0),
        ("object_denial_epoch", -1),
        ("scope_denial_epoch", 9007199254740992),
    ],
)
def test_counter_types_and_bounds(registry, field, value):
    rejected(
        lambda: k.encode_knowledge_record(
            replace(records(registry)[1], **{field: value}), registry=registry
        )
    )


@pytest.mark.parametrize(
    "payload", [b"\xef\xbb\xbf# Title\r\n", "# e\u0301\n\u00e9\r".encode(), b"a" * 1048576]
)
def test_original_payload_is_preserved_without_normalization(registry, payload):
    capture = records(registry, payload)[2]
    raw = k.encode_knowledge_record(capture, registry=registry)
    assert k.decode_knowledge_record(capture.kind, raw, registry=registry).payload_bytes == payload


@pytest.mark.parametrize("payload", [b"", b"a" * 1048577, b"bad\xff", b"a\0b"])
def test_payload_refuses_invalid_or_unbounded_originals(registry, payload):
    rejected(
        lambda: k.encode_knowledge_record(
            replace(records(registry)[2], payload_bytes=payload), registry=registry
        )
    )


@pytest.mark.parametrize(
    "metadata",
    [
        b'{"title":"X", "media_type":"text/markdown; charset=utf-8"}',
        canonical_json({"title": "X", "media_type": "text/plain"}),
        canonical_json({"title": "", "media_type": "text/markdown; charset=utf-8"}),
        canonical_json({"title": "x" * 513, "media_type": "text/markdown; charset=utf-8"}),
        canonical_json({"title": "X", "media_type": "text/markdown; charset=utf-8", "extra": True}),
    ],
)
def test_metadata_is_exact_closed_canonical_json(registry, metadata):
    rejected(
        lambda: k.encode_knowledge_record(
            replace(records(registry)[2], metadata_bytes=metadata), registry=registry
        )
    )


def test_metadata_and_revision_change_whole_record_identity(registry):
    capture = records(registry)[2]
    original = k.encode_knowledge_record(capture, registry=registry)
    changed = replace(
        capture,
        metadata_bytes=canonical_json(
            {"title": "Other", "media_type": "text/markdown; charset=utf-8"}
        ),
    )
    assert changed.payload_bytes == capture.payload_bytes
    assert k.encode_knowledge_record(changed, registry=registry) != original
    assert k.encode_knowledge_record(replace(capture, revision=2), registry=registry) != original


def test_source_timestamp_order_only_when_both_exist(registry):
    capture = records(registry)[2]
    k.encode_knowledge_record(replace(capture, source_created_at=STAMP), registry=registry)
    rejected(
        lambda: k.encode_knowledge_record(
            replace(
                capture, source_created_at=STAMP, source_modified_at="2026-12-11T12:00:00.000000Z"
            ),
            registry=registry,
        )
    )


@pytest.mark.parametrize("mutation", ["padding", "digest", "extra", "encoding"])
def test_wire_blob_custody_is_independently_verified(registry, mutation):
    capture = records(registry)[2]
    wire = json.loads(k.encode_knowledge_record(capture, registry=registry))
    blob = wire["payload_bytes"]
    if mutation == "padding":
        blob["data"] += "\n"
    elif mutation == "digest":
        blob["sha256"] = "0" * 64
    elif mutation == "extra":
        blob["unknown"] = None
    else:
        blob["encoding"] = "hex"
    rejected(
        lambda: k.decode_knowledge_record(capture.kind, canonical_json(wire), registry=registry)
    )


def test_base64_nonzero_pad_bits_refuse(registry):
    capture = records(registry, b"a")[2]
    wire = json.loads(k.encode_knowledge_record(capture, registry=registry))
    assert base64.b64decode("YR==") == b"a"
    wire["payload_bytes"]["data"] = "YR=="
    rejected(
        lambda: k.decode_knowledge_record(capture.kind, canonical_json(wire), registry=registry)
    )


@pytest.mark.parametrize(
    "raw",
    [
        b" " + b"{}",
        b'{"kind":1,"kind":1}',
        b"[" * 34 + b"0" + b"]" * 34,
        b"[" + b"0," * 100000 + b"0]",
        b" " * (2 * 1024 * 1024 + 1),
        b'{"kind":NaN}',
    ],
)
def test_malformed_or_expansive_json_is_rejected(registry, raw):
    rejected(lambda: k.decode_knowledge_record("markdown-source", raw, registry=registry))


def test_unknown_and_authority_kinds_refuse(registry):
    raw = k.encode_knowledge_record(source_record(), registry=registry)
    for kind in ("KnowledgeSourceRecord", "publication", "current-authority", "", True):
        rejected(lambda kind=kind: k.decode_knowledge_record(kind, raw, registry=registry))


def test_active_embedded_state_is_only_inert_data(registry):
    docs = documents()
    docs[1].update(
        state="active",
        approved_configuration_digest="c" * 64,
        credential_generation=1,
        credential_ref={
            "namespace_ref": "namespace-example",
            "secret_name": "secret-example",
            "key": "key-example",
            "consumer_id": "consumer-example",
        },
        verified_subject="subject-example",
        verified_provider_tenant="realm-example",
        last_verified_at=STAMP,
    )
    source = source_record(docs)
    raw = k.encode_knowledge_record(source, registry=registry)
    decoded = k.decode_knowledge_record(source.kind, raw, registry=registry)
    assert type(decoded) is k.KnowledgeSourceRecord
    assert not hasattr(decoded, "current_authority")


def test_hostile_subclasses_are_rejected_without_callbacks(registry):
    calls = []

    class Text(str):
        def __hash__(self):
            calls.append("hash")
            raise AssertionError

        def __len__(self):
            calls.append("len")
            raise AssertionError

        def encode(self, *a, **kw):
            calls.append("encode")
            raise AssertionError

    class Bytes(bytes):
        def __len__(self):
            calls.append("len")
            raise AssertionError

    class Tuple(tuple):
        def __iter__(self):
            calls.append("iter")
            raise AssertionError

    class Source(k.KnowledgeSourceRecord):
        def __getattribute__(self, name):
            calls.append("attr")
            raise AssertionError

    source, acl, capture = records(registry)
    rejected(
        lambda: k.encode_knowledge_record(
            replace(source, tenant_id=Text("tenant-example")), registry=registry
        )
    )
    rejected(
        lambda: k.encode_knowledge_record(
            replace(source, source_profile_bytes=Bytes(source.source_profile_bytes)),
            registry=registry,
        )
    )
    rejected(
        lambda: k.encode_knowledge_record(
            replace(acl, allow_principal_ids=Tuple(("x",))), registry=registry
        )
    )
    rejected(lambda: k.encode_knowledge_record(object.__new__(Source), registry=registry))
    rejected(lambda: k.decode_knowledge_record(Text("markdown-source"), b"{}", registry=registry))
    assert calls == []


def test_all_entrypoints_require_explicit_exact_registry(registry):
    values = records(registry)
    raw = k.encode_knowledge_record(values[0], registry=registry)
    for call in (
        lambda: k.encode_knowledge_record(values[0]),
        lambda: k.decode_knowledge_record(values[0].kind, raw),
        lambda: k.validate_markdown_record_set(*values),
    ):
        with pytest.raises(TypeError):
            call()
    rejected(lambda: k.encode_knowledge_record(values[0], registry=None))
    rejected(lambda: k.decode_knowledge_record(values[0].kind, raw, registry=None))
    rejected(lambda: k.validate_markdown_record_set(*values, registry=None))


def test_codec_performs_no_filesystem_reads_after_registry_setup(registry, monkeypatch):
    values = records(registry)

    def forbidden(*args, **kwargs):
        raise AssertionError("unexpected file access")

    monkeypatch.setattr(Path, "open", forbidden)
    for record in values:
        raw = k.encode_knowledge_record(record, registry=registry)
        k.decode_knowledge_record(record.kind, raw, registry=registry)
    k.validate_markdown_record_set(*values, registry=registry)


def test_decoding_detaches_mutable_wire_collections(registry):
    acl = records(registry)[1]
    wire = json.loads(k.encode_knowledge_record(acl, registry=registry))
    decoded = k.decode_knowledge_record(acl.kind, canonical_json(wire), registry=registry)
    wire["allow_principal_ids"].append("changed")
    assert decoded.allow_principal_ids == ("reader-example",)


def test_schema_projection_is_exact_and_adds_only_three_definitions():
    source = ROOT / "docs/contracts/schemas/domain.schema.json"
    assert (
        source.read_bytes()
        == (ROOT / "src/ai_support/data/schemas/domain.schema.json").read_bytes()
    )
    definitions = json.loads(source.read_bytes())["$defs"]
    for name in ("KnowledgeSourceRecord", "KnowledgeAclRecord", "KnowledgeCaptureRecord"):
        assert definitions[name]["additionalProperties"] is False
        assert set(definitions[name]["required"]) == set(definitions[name]["properties"])


def test_embedded_json_float_is_rejected_before_integer_schema_acceptance(registry):
    source = source_record()
    raw = source.connection_bytes.replace(b'"generation":1,', b'"generation":1.0,')
    assert raw != source.connection_bytes
    bad = replace(
        source,
        connection_bytes=raw,
        connection_reference=replace(source.connection_reference, content_digest=sha(raw)),
    )
    rejected(lambda: k.encode_knowledge_record(bad, registry=registry))


def test_registry_external_references_refuse_without_network(registry):
    registry.schema["$defs"]["KnowledgeSourceRecord"] = {
        "$ref": "https://schemas.example.com/unavailable"
    }
    rejected(lambda: k.encode_knowledge_record(source_record(), registry=registry))


@pytest.mark.parametrize(
    "index,field,value",
    [
        (0, "schema_version", 2),
        (0, "kind", "publication"),
        (0, "adapter_profile_id", "other"),
        (2, "object_type", "html"),
        (2, "parent_object_id", "parent"),
        (2, "canonical_url", "https://example.com"),
    ],
)
def test_forced_constant_mutation_cannot_change_the_record_contract(registry, index, field, value):
    record = records(registry)[index]
    object.__setattr__(record, field, value)
    rejected(lambda: k.encode_knowledge_record(record, registry=registry))


def test_independent_reference_schema_remains_unchanged_and_is_enforced(registry):
    source = source_record()
    reference = replace(source.source_profile_reference, recorded_from_seq=0)
    rejected(
        lambda: k.encode_knowledge_record(
            replace(source, source_profile_reference=reference), registry=registry
        )
    )
    reference = replace(source.source_profile_reference, recovery_generation=1)
    rejected(
        lambda: k.encode_knowledge_record(
            replace(source, source_profile_reference=reference), registry=registry
        )
    )


@pytest.mark.parametrize(
    "field", ["source_profile_bytes", "connection_bytes", "integration_identity_bytes"]
)
def test_embedded_snapshot_bound_is_checked_before_decoding(registry, field):
    rejected(
        lambda: k.encode_knowledge_record(
            replace(source_record(), **{field: b"x" * 65537}), registry=registry
        )
    )


@pytest.mark.parametrize("value", ["", "x" * 513, "bad\0id", "bad\ud800"])
def test_new_record_identifiers_have_exact_text_bounds(registry, value):
    rejected(
        lambda: k.encode_knowledge_record(
            replace(source_record(), tenant_id=value), registry=registry
        )
    )


def test_schema_is_valid_draft_2020_12(registry):
    from jsonschema import Draft202012Validator

    Draft202012Validator.check_schema(registry.schema)
