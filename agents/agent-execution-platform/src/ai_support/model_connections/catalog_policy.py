"""Explicit finite catalog permission; staging alone authorizes no provider GET."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from urllib.parse import urlsplit

from fastapi import HTTPException
from jsonschema import Draft202012Validator, ValidationError

from ai_support.contracts import DATA, canonical_json, strict_json
from ai_support.model_connections.credential_policy import hash_document, resolve_approval
from ai_support.model_gateway.catalog_transport import CatalogTransportPolicy, _tls

_SELECTOR = ("tenant_id", "application_project_id", "environment_id", "provider_profile_id")


@dataclass(frozen=True, repr=False)
class CatalogApproval:
    """Detached selected policy. This object does not authorize an operation."""

    canonical_bytes: bytes
    ca_pem: bytes

    @property
    def record(self):
        return strict_json(self.canonical_bytes)

    @property
    def transport(self):
        value = self.record
        return CatalogTransportPolicy(
            endpoint=value["endpoint"],
            provider_project_id=value["provider_project_id"],
            ca_pem=self.ca_pem,
            deadline_seconds=value["deadline_seconds"],
            max_response_bytes=value["max_response_bytes"],
            max_models=value["max_models"],
        )

    @property
    def digest(self):
        return hashlib.sha256(self.canonical_bytes).hexdigest()


@dataclass(frozen=True, repr=False)
class CatalogApprovals:
    """Validated protected startup snapshot; no environment or file lookup."""

    _canonical_bytes: bytes
    _ca_pem: bytes

    def approved_scopes(self, environment):
        """Finite project discovery scopes from this detached startup policy."""
        return tuple(
            sorted(
                {
                    (row["selector"]["tenant_id"], row["selector"]["application_project_id"])
                    for row in strict_json(self._canonical_bytes)
                    if row["selector"]["environment_id"] == environment
                }
            )
        )

    def scope_digests(self, tenant, project, environment):
        """All approved provider profiles in exactly one project/environment."""
        return tuple(
            CatalogApproval(canonical_json(row), self._ca_pem).digest
            for row in strict_json(self._canonical_bytes)
            if tuple(row["selector"][name] for name in _SELECTOR[:3])
            == (tenant, project, environment)
        )

    def resolve(self, tenant, project, settings):
        selector = {
            "tenant_id": tenant,
            "application_project_id": project,
            "environment_id": settings["environment_id"],
            "provider_profile_id": settings["provider_profile_id"],
        }
        rows = [row for row in strict_json(self._canonical_bytes) if row["selector"] == selector]
        if len(rows) != 1:
            raise ValueError("Catalog approval unavailable")
        return CatalogApproval(canonical_json(rows[0]), self._ca_pem)


def load_catalog_approvals(value, deployment, registry, staging):
    if value is None:
        return None
    try:
        if type(value) is bytes:
            value = strict_json(value, max_bytes=2_097_152)
        # Detach caller-owned dictionaries before validation and selection.
        # Preserve numeric token types: canonical JSON would normalize 1.0 to 1
        # before the exact-integer checks can reject that input.
        value = strict_json(
            json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8"),
            max_bytes=2_097_152,
        )
        schema = strict_json((DATA / "schemas/model-catalog-approvals.schema.json").read_bytes())
        Draft202012Validator(schema).validate(value)
        registry.validate("DeploymentProfile", deployment)
        if type(value["schema_version"]) is not int or value["schema_version"] != 1:
            raise ValueError
        deployment_hash = hash_document(deployment)
        if value["deployment_profile_sha256"] != deployment_hash:
            raise ValueError
        ca = value["ca_pem"].encode("ascii")
        _tls(ca)
        services = deployment["spec"]["services"]
        if len({row["binding_id"] for row in services}) != len(services):
            raise ValueError
        selected, admitted = set(), []
        for row in value["approvals"]:
            selector = tuple(row[name] for name in _SELECTOR)
            if selector in selected:
                raise ValueError
            selected.add(selector)
            for name, field in row.items():
                if type(field) is str and any(
                    ord(char) <= 32 or ord(char) == 127 for char in field
                ):
                    raise ValueError
                if (name.startswith("max_") or name == "deadline_seconds") and type(
                    field
                ) is not int:
                    raise ValueError
            previous = resolve_approval(
                staging,
                tenant=row["tenant_id"],
                project=row["application_project_id"],
                settings=row,
            )
            matches = [
                item for item in services if item["binding_id"] == row["model_service_binding_id"]
            ]
            if len(matches) != 1:
                raise ValueError
            binding = matches[0]
            if (
                binding["kind"] != "model"
                or previous["deployment_profile_sha256"] != deployment_hash
                or previous["service_binding_sha256"] != hash_document(binding)
            ):
                raise ValueError
            # The selected service declares the exact API base, not a caller URL.
            base = binding["endpoint"]
            parsed = urlsplit(base)
            if parsed.path != "/v1/" or not base.endswith("/v1/"):
                raise ValueError
            target = base + "models"
            policy = CatalogTransportPolicy(
                endpoint=target,
                provider_project_id=row["provider_project_id"],
                ca_pem=ca,
                deadline_seconds=row["deadline_seconds"],
                max_response_bytes=row["max_response_bytes"],
                max_models=row["max_models"],
            )
            admitted.append(
                {
                    "selector": {name: row[name] for name in _SELECTOR},
                    "profile": "nebius-token-factory-catalog-v1",
                    "endpoint": policy.endpoint,
                    "provider_project_id": policy.provider_project_id,
                    "deadline_seconds": policy.deadline_seconds,
                    "max_response_bytes": policy.max_response_bytes,
                    "max_models": policy.max_models,
                    "max_pending_checks": row["max_pending_checks"],
                    "staging_approval": previous,
                    "approval_row_sha256": hash_document(row),
                    "ca_sha256": hashlib.sha256(ca).hexdigest(),
                }
            )
        return CatalogApprovals(canonical_json(admitted), ca)
    except (
        HTTPException,
        ValidationError,
        KeyError,
        TypeError,
        ValueError,
        UnicodeError,
        RecursionError,
    ):
        raise ValueError("Invalid catalog approvals") from None
