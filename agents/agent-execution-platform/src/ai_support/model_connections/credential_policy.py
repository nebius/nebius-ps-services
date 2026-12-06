"""Closed operator approvals authorize staging, never provider qualification."""

import hashlib
import json
from urllib.parse import urljoin

from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from referencing import Registry, Resource

from ai_support.contracts import DATA, canonical_json, strict_json
from ai_support.domain import fail

MAX_INTEGER = 2**53 - 1
SELECTOR = (
    "tenant_id",
    "owner_scope",
    "application_project_id",
    "environment_id",
    "provider_profile_id",
)


def hash_document(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


def exact_integer(value):
    return type(value) is int and 1 <= value <= MAX_INTEGER


def _identity(value):
    return (
        isinstance(value, str)
        and 1 <= len(value) <= 512
        and not any(ord(char) < 32 or ord(char) == 127 for char in value)
    )


def load_approvals(value, deployment, registry):
    """Retain detached canonical metadata; serialized inputs use strict JSON."""
    if value is None:
        return None
    if isinstance(value, bytes):
        value = strict_json(value)
    schema = strict_json((DATA / "schemas/model-credential-approvals.schema.json").read_bytes())
    resources = (
        Registry()
        .with_resources(
            [
                (schema["$id"], Resource.from_contents(schema)),
                (
                    urljoin(schema["$id"], "domain.schema.json"),
                    Resource.from_contents(registry.schema),
                ),
                (registry.schema["$id"], Resource.from_contents(registry.schema)),
            ]
        )
        .crawl()
    )
    try:
        Draft202012Validator(schema, registry=resources, format_checker=FormatChecker()).validate(
            value
        )
        registry.validate("DeploymentProfile", deployment)
        if type(value["schema_version"]) is not int or value["schema_version"] != 1:
            raise ValueError
        deployment_hash = hash_document(deployment)
        if value["deployment_profile_sha256"] != deployment_hash:
            raise ValueError
        services = deployment["spec"]["services"]
        if len({row["binding_id"] for row in services}) != len(services):
            raise ValueError
        selected, admitted = set(), []
        for row in value["approvals"]:
            selector = tuple(row[field] for field in SELECTOR)
            if selector in selected:
                raise ValueError
            selected.add(selector)
            if any(
                not _identity(row[field])
                for field in (
                    "tenant_id",
                    "environment_id",
                    "provider_profile_id",
                    "model_service_binding_id",
                )
            ):
                raise ValueError
            if row["owner_scope"] == "tenant":
                if row["application_project_id"] is not None:
                    raise ValueError
            elif row["owner_scope"] != "project" or not _identity(row["application_project_id"]):
                raise ValueError
            binding = next(
                (
                    item
                    for item in services
                    if item["binding_id"] == row["model_service_binding_id"]
                ),
                None,
            )
            profile = row["authentication_profile"]
            registry.validate("ProviderAuthenticationProfile", profile)
            if (
                binding is None
                or binding["kind"] != "model"
                or "workload_identity_binding_id" in binding
                or profile["target"]["kind"] != "model_provider"
                or profile["auth_profile"] != "service_api_key"
                or profile["credential_scheme"] != "bearer_api_key"
                or profile["client_registration"] != "none"
                or profile["refresh_policy"] != "none"
                or binding["binding_id"] not in profile["allowed_destination_binding_ids"]
            ):
                raise ValueError
            pending = [profile]
            while pending:
                item = pending.pop()
                if isinstance(item, str) and any(ord(c) < 32 or ord(c) == 127 for c in item):
                    raise ValueError
                if isinstance(item, dict):
                    pending.extend(item.values())
                elif isinstance(item, list):
                    pending.extend(item)
            admitted.append(
                {
                    "selector": {field: row[field] for field in SELECTOR},
                    "approval_sha256": hash_document(row),
                    "authentication_profile_sha256": hash_document(profile),
                    "service_binding_sha256": hash_document(binding),
                    "deployment_profile_sha256": deployment_hash,
                }
            )
        return canonical_json(admitted)
    except (ValidationError, KeyError, TypeError, ValueError, UnicodeError):
        raise ValueError("Invalid model credential approvals") from None


def resolve_approval(snapshot, *, tenant, project, settings):
    if snapshot is None:
        fail(503)
    selector = {
        "tenant_id": tenant,
        "owner_scope": "tenant" if project is None else "project",
        "application_project_id": project,
        "environment_id": settings["environment_id"],
        "provider_profile_id": settings["provider_profile_id"],
    }
    matching = [row for row in json.loads(snapshot) if row["selector"] == selector]
    if not matching:
        fail(503)
    if len(matching) != 1:
        fail(503)
    return {key: value for key, value in matching[0].items() if key != "selector"}
