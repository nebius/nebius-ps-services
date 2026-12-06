"""Bounded signed project-model declarations and pure compilation, never authority.

The protected publication owner must read actual immutable application revisions
and qualification through their owning readers before invoking the private compiler.
These comparisons neither authenticate supplied bytes nor authorize publication.
"""

from __future__ import annotations

import copy
import hashlib
from dataclasses import dataclass

from jsonschema import Draft202012Validator, FormatChecker, ValidationError, validators
from starlette.exceptions import HTTPException

from ai_support.contracts import ContractRegistry, canonical_json, strict_json

MAX_PUBLICATIONS = 256
MAX_PUBLICATION_BYTES = 64 * 1024
MAX_PAYLOAD_BYTES = 1024 * 1024
_SCOPE = ("tenant_id", "application_project_id", "environment_id", "configuration_id")
_Validator = validators.extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine(
        "integer", lambda checker, value: type(value) is int
    ),
)


@dataclass(frozen=True, slots=True, repr=False)
class ProjectModelPublication:
    """Immutable declared content, not an authenticated or current binding."""

    publication_bytes: bytes
    publication_id: str
    publication_sha256: str
    tenant_id: str
    application_project_id: str
    environment_id: str
    configuration_id: str
    configuration_revision: int
    candidate_digest: str
    qualification_record_id: str
    qualification_digest: str


@dataclass(frozen=True, slots=True, repr=False)
class CompiledProjectModelPublication:
    """Pure result; the actual owner rechecks this original cutoff at commit."""

    publication: ProjectModelPublication
    qualification_valid_until: str


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _json(raw: bytes, limit: int = MAX_PAYLOAD_BYTES):
    if type(raw) is not bytes or not 0 < len(raw) <= limit:
        raise ValueError("project_model_publication_bytes")
    value = strict_json(raw, max_bytes=limit)
    if canonical_json(value) != raw:
        raise ValueError("project_model_publication_canonical")
    return value


def _scalars(value) -> None:
    pending = [value]
    while pending:
        item = pending.pop()
        if type(item) is str:
            if not item or len(item) > 512 or "\x00" in item:
                raise ValueError("project_model_publication_scalar")
            item.encode("utf-8", errors="strict")
        elif type(item) is int:
            if not 0 <= item <= 2**53 - 1:
                raise ValueError("project_model_publication_scalar")
        elif type(item) is dict:
            pending.extend(item.keys())
            pending.extend(item.values())
        elif type(item) is list:
            pending.extend(item)
        elif item is not None and type(item) is not bool:
            raise ValueError("project_model_publication_scalar")


def _validate(name, value, schema, *, bounded_scalars=True) -> None:
    _Validator({**schema, "$ref": "#/$defs/" + name}, format_checker=FormatChecker()).validate(
        value
    )
    if bounded_scalars:
        _scalars(value)


def _one(rows, key, identity):
    matches = [row for row in rows if row[key] == identity]
    if len(matches) != 1:
        raise ValueError("project_model_publication_reference")
    return matches[0]


def _static(entry, profile):
    settings = entry["settings"]
    spec = profile["spec"]
    model = _one(spec["model_profiles"], "profile_id", settings["model_profile_id"])
    service = _one(spec["services"], "binding_id", model["binding_id"])
    if (
        _digest(canonical_json(model)) != entry["model_profile_digest"]
        or _digest(canonical_json(service)) != entry["provider_binding_digest"]
        or model["provider_revision"] != settings["provider_revision"]
        or model["protocol"] != "responses"
        or not model["role_ids"]
        or service["kind"] != "model"
        or service["secret_refs"]
        or "workload_identity_binding_id" in service
    ):
        raise ValueError("project_model_publication_target")
    for key in ("max_output_tokens", "max_cost_microunits", "deadline_seconds"):
        if type(model[key]) is not int or settings[key] > model[key]:
            raise ValueError("project_model_publication_ceiling")
    return model, service


def _entry(value, schema) -> ProjectModelPublication:
    _validate("ProjectModelPublication", value, schema)
    raw = canonical_json(value)
    if len(raw) > MAX_PUBLICATION_BYTES:
        raise ValueError("project_model_publication_bytes")
    expected = "pmp:" + _digest(
        canonical_json({key: item for key, item in value.items() if key != "publication_id"})
    )
    if value["publication_id"] != expected:
        raise ValueError("project_model_publication_id")
    # This is the existing immutable project candidate formula, not a whole-P hash.
    candidate = _digest(
        canonical_json(
            {
                **{key: value[key] for key in _SCOPE[:3]},
                "settings": value["settings"],
                "source_pins": value["source_pins"],
            }
        )
    )
    if candidate != value["candidate_digest"]:
        raise ValueError("project_model_publication_candidate")
    return ProjectModelPublication(
        publication_bytes=raw,
        publication_id=expected,
        publication_sha256=_digest(raw),
        **{key: value[key] for key in _SCOPE},
        configuration_revision=value["configuration_revision"],
        candidate_digest=candidate,
        qualification_record_id=value["qualification_record_id"],
        qualification_digest=value["qualification_digest"],
    )


def _check_project_model_publications(profile, *, schema=None):
    """Shared declaration semantics after the calling owner validates its schema."""
    try:
        spec = profile["spec"]
        if "project_model_publications" not in spec:
            return ()
        if len(canonical_json(profile)) > MAX_PAYLOAD_BYTES:
            raise ValueError("project_model_publication_bytes")
        rows = spec["project_model_publications"]
        if type(rows) is not list or not 1 <= len(rows) <= MAX_PUBLICATIONS:
            raise ValueError("project_model_publication_count")
        schema = ContractRegistry().schema if schema is None else schema
        entries = tuple(_entry(row, schema) for row in rows)
        keys = [tuple(row[key] for key in _SCOPE) for row in rows]
        if keys != sorted(keys) or len(set(keys)) != len(keys):
            raise ValueError("project_model_publication_order")
        if len({entry.publication_id for entry in entries}) != len(entries):
            raise ValueError("project_model_publication_duplicate")
        for row in rows:
            _static(row, profile)
        return entries
    except (KeyError, TypeError, UnicodeError, RecursionError, ValidationError):
        raise ValueError("project_model_publication_schema") from None


def parse_project_model_publications(*, raw_payload: bytes) -> tuple[ProjectModelPublication, ...]:
    """Parse a complete bounded canonical payload; no signature or Q authentication."""
    try:
        profile = _json(raw_payload)
        schema = ContractRegistry().schema
        payload_schema = copy.deepcopy(schema["$defs"]["DeploymentProfile"])
        required = payload_schema["properties"]["spec"]["required"]
        for key in ("configuration_digest", "release_manifest_digest"):
            required.remove(key)
        _Validator(
            {**payload_schema, "$defs": schema["$defs"]}, format_checker=FormatChecker()
        ).validate(profile)
        return _check_project_model_publications(profile, schema=schema)
    except (KeyError, TypeError, UnicodeError, RecursionError, ValidationError):
        raise ValueError("project_model_publication_schema") from None


def mapping_for_publication(raw_authenticated_payload: bytes, *, publication_id: str) -> bytes:
    """Exact deterministic lookup; the name does not authenticate the supplied bytes."""
    if type(publication_id) is not str:
        raise ValueError("project_model_publication_identity")
    for entry in parse_project_model_publications(raw_payload=raw_authenticated_payload):
        if entry.publication_id == publication_id:
            return entry.publication_bytes
    raise ValueError("project_model_publication_missing")


def _check_project_model_references(profile, registry, *, expected_environment_id, schema):
    """Join declarations in the existing original-signature verification facade."""
    entries = _check_project_model_publications(profile, schema=schema)
    for entry in entries:
        value = strict_json(entry.publication_bytes)
        settings = value["settings"]
        model, service = _static(value, profile)
        auth = _one(
            registry["authentication_profiles"], "profile_id", value["authentication_profile_id"]
        )
        if (
            entry.environment_id != expected_environment_id
            or _digest(canonical_json(auth)) != value["authentication_profile_digest"]
            or auth["auth_profile"] != "none"
            or auth["target"]["kind"] != "model_provider"
            or service["binding_id"] not in auth["allowed_destination_binding_ids"]
        ):
            raise ValueError("project_model_publication_authentication")
        wire = _one(registry["model_wire_contracts"], "wire_contract_id", model["wire_contract_id"])
        if (
            wire["protocol"] != "responses"
            or wire["provider_revision"] != settings["provider_revision"]
        ):
            raise ValueError("project_model_publication_wire")
    return tuple(
        (entry.publication_id, entry.qualification_record_id, entry.qualification_digest)
        for entry in entries
    )


def _compile_project_model_publication(
    *,
    captured_project_revision_bytes: bytes,
    captured_connection_revision_bytes: bytes,
    original_profile_bytes: bytes,
    original_approval_bytes: bytes,
    target_payload_bytes: bytes,
    raw_registry: bytes,
    raw_qualification: bytes,
) -> CompiledProjectModelPublication:
    """Compare exact owner-read facts. A caller-supplied record grants no authority.

    Only the protected publication owner calls this after genuine current readers.
    The Q decoder supplies structural validation, never proof of its provenance.
    Current permission/recovery/revocation and finite expiry remain owner checks,
    including a fresh database-clock check after waits at final activation.
    """
    # Local imports avoid a configuration/policy cycle and leave the pure mapping
    # lookup independent of the qualification producer's application/DB machinery.
    from ai_support.model_configurations import policy
    from ai_support.model_configurations.qualification import decode_model_qualification

    try:
        schema = ContractRegistry().schema
        project = _json(captured_project_revision_bytes, MAX_PUBLICATION_BYTES)
        connection = _json(captured_connection_revision_bytes, MAX_PUBLICATION_BYTES)
        base = _json(original_profile_bytes)
        approvals = _json(original_approval_bytes)
        target = _json(target_payload_bytes)
        registry = _json(raw_registry)
        qualification = decode_model_qualification(raw_qualification)
        q = qualification.record
        if (
            q["status"] != "succeeded"
            or canonical_json(q["project_revision"]) != captured_project_revision_bytes
            or canonical_json(q["connection_revision"]) != captured_connection_revision_bytes
            or q["base"]["profile_sha256"] != _digest(original_profile_bytes)
            or q["base"]["desired_revision"]["configuration_digest"]
            != base["spec"]["configuration_digest"]
            or q["base"]["release_manifest_digest"] != base["spec"]["release_manifest_digest"]
            or q["deployment_id"] != base["metadata"]["name"]
            or q["environment_id"] != project["environment_id"]
        ):
            raise ValueError("project_model_publication_qualification")

        # Only mapping and enclosing publication digests may differ. No target,
        # execution policy, schema, runtime, connection or static profile rebasing.
        def static(document):
            result = copy.deepcopy(document)
            for key in (
                "project_model_publications",
                "configuration_digest",
                "release_manifest_digest",
            ):
                result["spec"].pop(key, None)
            return result

        if canonical_json(static(base)) != canonical_json(static(target)):
            raise ValueError("project_model_publication_rebase")
        _validate("RegistryBundle", registry, schema, bounded_scalars=False)
        inner = _digest(
            canonical_json(
                {
                    key: val
                    for key, val in registry.items()
                    if key not in {"digest", "signature_ref"}
                }
            )
        )
        if registry["digest"] != inner or target["spec"]["policy_bundle_digest"] != inner:
            raise ValueError("project_model_publication_registry")
        snapshot = policy.load_approvals(approvals, base, ContractRegistry())
        settings = project["settings"]
        approved, binding_digest = policy.resolve_settings(
            snapshot,
            settings,
            tenant=project["tenant_id"],
            project=project["application_project_id"],
            environment=project["environment_id"],
        )
        if (
            connection["tenant_id"] != project["tenant_id"]
            or connection["application_project_id"] != project["application_project_id"]
            or connection["connection_id"] != settings["connection_id"]
            or project["connection_id"] != settings["connection_id"]
            or connection["revision"] != project["connection_revision"]
            or connection["revision"] != project["source_pins"]["connection_revision"]
            or connection["settings"]["environment_id"] != project["environment_id"]
            or connection["settings"]["provider_profile_id"] != settings["provider_profile_id"]
            or connection["settings"]["provider_metadata"]["kind"] != "self_hosted"
            or policy.digest(connection["settings"]) != connection["candidate_digest"]
        ):
            raise ValueError("project_model_publication_connection")
        pins = policy.source_pins(
            approved,
            tenant=project["tenant_id"],
            project=project["application_project_id"],
            environment=project["environment_id"],
            settings=settings,
            connection=(
                connection["revision"],
                connection["settings"],
                connection["credential_connection_id"],
            ),
            binding_digest=binding_digest,
        )
        if (
            pins != project["source_pins"]
            or policy.candidate_digest(
                tenant=project["tenant_id"],
                project=project["application_project_id"],
                environment=project["environment_id"],
                settings=settings,
                pins=pins,
            )
            != project["candidate_digest"]
        ):
            raise ValueError("project_model_publication_source")
        selected = q["selected"]
        value = {
            **{key: project[key] for key in _SCOPE},
            "configuration_revision": project["revision"],
            "candidate_digest": project["candidate_digest"],
            "connection_owner_scope": "project",
            "credential_connection_id": connection["credential_connection_id"],
            **{
                key: selected[key]
                for key in (
                    "model_profile_digest",
                    "provider_binding_digest",
                    "authentication_profile_id",
                    "authentication_profile_digest",
                    "auth_profile",
                    "credential_generation",
                    "connection_grant_revision",
                )
            },
            "qualification_record_id": q["qualification_id"],
            "qualification_digest": qualification.digest,
            "settings": settings,
            "source_pins": pins,
        }
        value["publication_id"] = "pmp:" + _digest(canonical_json(value))
        entry = _entry(value, schema)
        # Validate the actual target inventory first, then compile this scope into
        # a detached candidate without discarding another project's declarations.
        parse_project_model_publications(raw_payload=target_payload_bytes)
        rows = [
            row
            for row in target["spec"].get("project_model_publications", [])
            if tuple(row[key] for key in _SCOPE) != tuple(value[key] for key in _SCOPE)
        ]
        target["spec"]["project_model_publications"] = sorted(
            [*rows, value], key=lambda row: tuple(row[key] for key in _SCOPE)
        )
        _check_project_model_references(
            target, registry, expected_environment_id=project["environment_id"], schema=schema
        )
        model, _ = _static(value, target)
        wire = _one(registry["model_wire_contracts"], "wire_contract_id", model["wire_contract_id"])
        if any(
            selected[key] != expected
            for key, expected in {
                "wire_contract_id": wire["wire_contract_id"],
                "wire_contract_digest": _digest(canonical_json(wire)),
                "execution_policy_sha256": wire["execution_policy_sha256"],
                "request_schema_sha256": wire["request_schema_sha256"],
                "event_schema_sha256": wire["event_schema_sha256"],
                "runtime_digest": wire["runtime_digest"],
            }.items()
        ):
            raise ValueError("project_model_publication_qualification_pins")
        return CompiledProjectModelPublication(entry, q["valid_until"])
    except (KeyError, TypeError, UnicodeError, RecursionError, ValidationError, HTTPException):
        raise ValueError("project_model_publication_schema") from None
