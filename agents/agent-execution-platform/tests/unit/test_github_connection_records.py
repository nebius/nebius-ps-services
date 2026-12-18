"""Inert correspondence only; these fixtures authenticate no producer or scope."""

import dataclasses
import hashlib
from datetime import UTC, datetime, timedelta

import pytest

from ai_support.contracts import canonical_json
from ai_support.credential_connections import github_records as records


def scope_document():
    value = {
        name: name.replace("_", "-")
        for name in [
            "tenant_id",
            "application_project_id",
            "environment_id",
            "source_profile_id",
            "corpus_id",
            "connection_id",
            "integration_profile_id",
            "integration_identity_id",
            "authentication_profile_id",
            "destination_binding_id",
            "provider_definition_id",
            "resource_id",
            "acquisition_identity_binding_id",
            "entitlement_resolver_id",
            "denial_evidence_ref",
        ]
    }
    payload = b"\xef\xbb\xbf# Exact Markdown\n\nUnicode: \xe4\xb8\xad\xf0\x9f\x98\x80\r\n"
    value.update(
        schema_version=1,
        kind="github-markdown-scope",
        api_origin=records.API_ORIGIN,
        api_version=records.API_VERSION,
        app_id=101,
        app_client_id="fixture-client",
        installation_id=202,
        account_id=303,
        account_type="Organization",
        repository={
            "id": 404,
            "owner_id": 303,
            "owner_login": "fixture-owner",
            "name": "allowed",
            "private": False,
        },
        denial_repository={
            "id": 405,
            "owner_id": 303,
            "owner_login": "fixture-owner",
            "name": "denied",
            "private": True,
        },
        object={
            "commit_sha1": "a" * 40,
            "path": "docs/readme.md",
            "blob_sha1": hashlib.sha1(
                b"blob " + str(len(payload)).encode() + b"\x00" + payload
            ).hexdigest(),
            "payload_sha256": records.sha(payload),
            "maximum_bytes": 1024,
        },
        permissions=dict(records.PERMISSIONS),
    )
    return value, payload


def intent_document(scope):
    value = {
        name: name.replace("_", "-")
        for name in [
            "deployment_id",
            "operation_id",
            "identity_id",
            "native_profile_id",
            "review_evidence_id",
            "recovery_generation",
        ]
    }
    value.update(
        {
            name: 1
            for name in [
                "connection_generation",
                "authorization_generation",
                "credential_generation",
                "identity_generation",
                "native_profile_revision",
                "desired_generation",
                "configuration_head_revision",
            ]
        }
    )
    value.update(
        {
            name: "b" * 64
            for name in [
                "identity_intent_digest",
                "native_configuration_digest",
                "reviewed_configuration_digest",
                "configuration_digest",
                "import_receipt_sha256",
                "release_manifest_digest",
                "registry_sha256",
                "custody_binding_sha256",
            ]
        }
    )
    value.update(
        schema_version=1,
        kind="github-app-custody-intent",
        scope_sha256=records.sha(canonical_json(scope)),
    )
    value.update(
        {
            name: scope[name]
            for name in ("tenant_id", "application_project_id", "environment_id", "connection_id")
        }
    )
    value["identity_id"] = scope["integration_identity_id"]
    value["secret_ref"] = {
        "namespace_ref": "fixture-namespace",
        "secret_name": "aep-github-credential-" + value["operation_id"],
        "key": "private_key",
        "consumer_id": scope["acquisition_identity_binding_id"],
    }
    return value


def complete_records():
    value, payload = scope_document()
    scope = records.GitHubScope(canonical_json(value))
    intent = records.GitHubCustodyIntent(canonical_json(intent_document(value)))
    staged = records.GitHubStagedCredential(
        canonical_json(
            {
                "schema_version": 1,
                "kind": "github-app-staged-credential",
                "custody_intent_sha256": intent.sha256,
                "custody_binding_sha256": intent.document["custody_binding_sha256"],
                "namespace": "fixture-namespace",
                "name": intent.document["secret_ref"]["secret_name"],
                "uid": "fixture-secret-uid",
                "credential_generation": 1,
                "key": "private_key",
                "public_key_spki_sha256": "c" * 64,
            }
        )
    )
    metadata = tuple(canonical_json({"metadata_index": n}) for n in range(8))
    original = {
        "schema_version": 1,
        "kind": "github-app-verification-observation",
        "scope_sha256": scope.sha256,
        "custody_intent_sha256": intent.sha256,
        "staged_credential_sha256": staged.sha256,
        "started_at": "2026-12-13T00:00:00Z",
        "completed_at": "2026-12-13T00:00:01Z",
        "token_expires_at": "2026-12-13T00:01:00Z",
        "observed_app_id": value["app_id"],
        "observed_app_client_id": value["app_client_id"],
        "observed_installation_id": value["installation_id"],
        "observed_account_id": value["account_id"],
        "observed_account_type": value["account_type"],
        "observed_repository_id": value["repository"]["id"],
        "observed_repository_owner_id": value["repository"]["owner_id"],
        "observed_repository_private": False,
        "observed_repository_ids": [value["repository"]["id"]],
        "observed_permissions": dict(records.PERMISSIONS),
        "denial_repository_id": value["denial_repository"]["id"],
        "denial_http_status": 404,
        "denial_evidence_sha256": "d" * 64,
        "commit_sha1": value["object"]["commit_sha1"],
        "path": value["object"]["path"],
        "blob_sha1": value["object"]["blob_sha1"],
        "payload_sha256": value["object"]["payload_sha256"],
        "payload_bytes": len(payload),
        "tree_response_sha256s": [records.sha(raw) for raw in metadata[6:]],
    }
    for index, field in enumerate(
        (
            "app_response_sha256",
            "installation_response_sha256",
            "repository_list_response_sha256",
            "repository_response_sha256",
        )
    ):
        original[field] = records.sha(metadata[index])
    original["commit_response_sha256"] = records.sha(metadata[5])
    return (
        scope,
        intent,
        staged,
        records.GitHubVerificationOriginal(canonical_json(original)),
        metadata,
        payload,
    )


def test_exact_inert_correspondence_and_immutable_result():
    scope, intent, staged, original, metadata, payload = complete_records()
    records.correspondence(scope, intent, staged, original)
    result = records.GitHubReadResult(original.raw, metadata, payload)
    assert result.payload_bytes == payload and result.payload_bytes.startswith(b"\xef\xbb\xbf")
    assert result.public_metadata_originals == metadata
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.payload_bytes = b"different"
    detached = scope.document
    detached["repository"]["id"] = 999
    assert scope.document["repository"]["id"] == 404
    assert "fixture" not in repr(scope) + repr(result)


def test_dot_repository_and_exact_limits_remain_inert_valid_names():
    value, _ = scope_document()
    value["repository"]["name"] = ".github"
    value["app_client_id"] = "a" * 128
    value["tenant_id"] = "中" * 512
    value["object"]["maximum_bytes"] = records.MAX_PAYLOAD
    scope = records.GitHubScope(canonical_json(value))
    assert scope.document == value


@pytest.mark.parametrize("index", range(4))
def test_closed_required_canonical_records(index):
    record = complete_records()[index]
    value = record.document
    bad = [
        record.raw + b"\n",
        b" " + record.raw,
        b'{"schema_version":1,' + record.raw[1:],
        record.raw.replace(b'"schema_version":1', b'"schema_version":1.0'),
        record.raw.replace(b'"schema_version":1', b'"schema_version":true'),
        b"x" * (records.MAX_RECORD + 1),
    ]
    for field in value:
        changed = dict(value)
        changed.pop(field)
        bad.append(canonical_json(changed))
    bad.append(canonical_json({**value, "unknown": "value"}))
    for raw in bad:
        with pytest.raises(records.GitHubPreparationError):
            type(record)(raw)


def test_every_integer_field_refuses_boolean_and_out_of_range_values():
    for record in complete_records()[:4]:
        for field, original in record.document.items():
            if type(original) is not int:
                continue
            for replacement in (True, False, -1, 0):
                value = record.document
                value[field] = replacement
                with pytest.raises(records.GitHubPreparationError):
                    type(record)(canonical_json(value))


def test_all_enclosing_input_bytes_bind_the_next_record():
    chain = complete_records()[:4]
    for index in range(3):
        record = chain[index]
        for field, prior in record.document.items():
            if type(prior) is str and field not in {"kind", "api_origin", "api_version"}:
                value = record.document
                if len(prior) in {40, 64} and set(prior) <= set("0123456789abcdef"):
                    value[field] = "e" * len(prior)
                elif field == "account_type":
                    value[field] = "User"
                elif field == "key":
                    continue
                else:
                    value[field] = prior + "-changed"
                selected = list(chain)
                with pytest.raises(records.GitHubPreparationError):
                    selected[index] = type(record)(canonical_json(value))
                    records.correspondence(*selected)


@pytest.mark.parametrize("field", ["started_at", "completed_at", "token_expires_at"])
@pytest.mark.parametrize(
    "value",
    ["2026-12-13T00:00:01+00:00", "2026-12-13T00:00:01.000Z", "2026-13-13T00:00:01Z", "2026-12-13"],
)
def test_times_are_exact_utc_seconds(field, value):
    original = complete_records()[3].document
    original[field] = value
    with pytest.raises(records.GitHubPreparationError):
        records.GitHubVerificationOriginal(canonical_json(original))


@pytest.mark.parametrize(
    "path",
    [
        "readme.txt",
        "../readme.md",
        "/readme.md",
        "x//readme.md",
        "x/./readme.md",
        "x/../readme.md",
        "x\\readme.md",
        "x\x00.md",
        "x\n.md",
        "/".join(["x"] * 16 + ["readme.md"]),
        "x" * 253 + ".md",
        "中" * 86 + ".md",
        "/".join(["x" * 254] * 5 + ["readme.md"]),
    ],
)
def test_scope_refuses_unsafe_or_unbounded_paths(path):
    value, _ = scope_document()
    value["object"]["path"] = path
    with pytest.raises(records.GitHubPreparationError):
        records.GitHubScope(canonical_json(value))


@pytest.mark.parametrize(
    "kind",
    [
        "boolean-id",
        "float-id",
        "zero-id",
        "oversized-id",
        "private",
        "write",
        "extra-permission",
        "same-denial",
        "branch",
        "blob-upper",
        "digest-upper",
        "payload-zero",
        "payload-oversize",
        "client-unicode",
        "client-oversize",
        "owner-path",
        "repo-query",
        "wrong-version",
    ],
)
def test_scope_type_and_boundaries(kind):
    value, _ = scope_document()
    changes = {
        "boolean-id": lambda: value.update(app_id=True),
        "float-id": lambda: value.update(app_id=1.0),
        "zero-id": lambda: value.update(app_id=0),
        "oversized-id": lambda: value.update(app_id=records.SAFE_INTEGER + 1),
        "private": lambda: value["repository"].update(private=True),
        "write": lambda: value["permissions"].update(contents="write"),
        "extra-permission": lambda: value["permissions"].update(issues="read"),
        "same-denial": lambda: value["denial_repository"].update(id=404),
        "branch": lambda: value["object"].update(commit_sha1="main"),
        "blob-upper": lambda: value["object"].update(blob_sha1="A" * 40),
        "digest-upper": lambda: value["object"].update(payload_sha256="A" * 64),
        "payload-zero": lambda: value["object"].update(maximum_bytes=0),
        "payload-oversize": lambda: value["object"].update(maximum_bytes=records.MAX_PAYLOAD + 1),
        "client-unicode": lambda: value.update(app_client_id="é"),
        "client-oversize": lambda: value.update(app_client_id="a" * 129),
        "owner-path": lambda: value["repository"].update(owner_login="../other"),
        "repo-query": lambda: value["repository"].update(name="repo?x"),
        "wrong-version": lambda: value.update(api_version="2022-11-28"),
    }
    changes[kind]()
    # Integral JSON floats canonicalize as integers. Supply the noncanonical
    # lexical float explicitly rather than pretending canonical bytes retain it.
    if kind == "float-id":
        raw = canonical_json(value).replace(b'"app_id":1', b'"app_id":1.0')
    elif kind == "oversized-id":
        raw = canonical_json(scope_document()[0]).replace(
            b'"app_id":101', b'"app_id":9007199254740992'
        )
    else:
        raw = canonical_json(value)
    with pytest.raises(records.GitHubPreparationError):
        records.GitHubScope(raw)


@pytest.mark.parametrize("index", [1, 2, 3])
def test_each_cross_binding_substitution(index):
    original = complete_records()[:4]
    record = original[index]
    fields = {
        1: [
            "scope_sha256",
            "tenant_id",
            "application_project_id",
            "environment_id",
            "connection_id",
            "identity_id",
        ],
        2: [
            "custody_intent_sha256",
            "custody_binding_sha256",
            "namespace",
            "name",
            "credential_generation",
        ],
        3: [
            "scope_sha256",
            "custody_intent_sha256",
            "staged_credential_sha256",
            "observed_app_id",
            "observed_app_client_id",
            "observed_installation_id",
            "observed_account_id",
            "observed_account_type",
            "observed_repository_owner_id",
            "denial_repository_id",
            "commit_sha1",
            "path",
            "blob_sha1",
            "payload_sha256",
        ],
    }[index]
    for field in fields:
        value = record.document
        old = value[field]
        value[field] = (
            old + 1
            if type(old) is int
            else ("0" * len(old) if field.endswith(("sha256", "sha1")) else "different")
        )
        if field == "observed_account_type":
            value[field] = "User"
        if field == "path":
            value[field] = "other/readme.md"
        changed = list(original)
        changed[index] = type(record)(canonical_json(value))
        with pytest.raises(records.GitHubPreparationError):
            records.correspondence(*changed)


@pytest.mark.parametrize(
    "kind",
    [
        "metadata-order",
        "metadata-byte",
        "payload-byte",
        "payload-nul",
        "payload-utf8",
        "mutable-metadata",
    ],
)
def test_result_binds_exact_retained_bytes(kind):
    _, _, _, original, metadata, payload = complete_records()
    if kind == "metadata-order":
        metadata = (metadata[1], metadata[0], *metadata[2:])
    elif kind == "metadata-byte":
        metadata = (metadata[0] + b" ", *metadata[1:])
    elif kind == "payload-byte":
        payload += b"\n"
    elif kind == "payload-nul":
        payload += b"\x00"
    elif kind == "payload-utf8":
        payload += b"\xff"
    else:
        metadata = list(metadata)
    with pytest.raises(records.GitHubPreparationError):
        records.GitHubReadResult(original.raw, metadata, payload)


def test_denial_evidence_closed_shape_and_complete_hash_preservation():
    scope = complete_records()[0]
    now = datetime.now(UTC)
    value = {
        "schema_version": 1,
        "kind": "github-private-repository-denial-evidence",
        "evidence_id": scope.document["denial_evidence_ref"],
        "issuer_id": "independent-fixture-issuer",
        "app_id": scope.document["app_id"],
        "installation_id": scope.document["installation_id"],
        "repository": scope.document["denial_repository"],
        "observed_at": records.utc_seconds(now - timedelta(seconds=1)),
        "expires_at": records.utc_seconds(now + timedelta(minutes=1)),
        "original_sha256": "d" * 64,
    }
    evidence = records.GitHubDenialEvidence(canonical_json(value))
    records.denial_correspondence(scope, evidence)
    for field in value:
        changed = dict(value)
        changed.pop(field)
        with pytest.raises(records.GitHubPreparationError):
            records.GitHubDenialEvidence(canonical_json(changed))
    for raw in [
        evidence.raw + b"\n",
        b'{"app_id":101,' + evidence.raw[1:],
        canonical_json({**value, "approved": True}),
        evidence.raw.replace(b'"app_id":101', b'"app_id":true'),
    ]:
        with pytest.raises(records.GitHubPreparationError):
            records.GitHubDenialEvidence(raw)
    for field in ("issuer_id", "original_sha256"):
        changed = dict(value)
        changed[field] = "e" * 64 if field.endswith("sha256") else "different-issuer"
        other = records.GitHubDenialEvidence(canonical_json(changed))
        # Correspondence authenticates neither issuer; the complete hash keeps
        # this distinction for the later durable owner's genuine verification.
        records.denial_correspondence(scope, other)
        assert other.sha256 != evidence.sha256
