"""Original-owned active source declarations; no grant or provider qualification."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from starlette.requests import Request

from ai_support.configuration_artifacts import _schemas
from ai_support.configuration_native_resources import _payload, _scalars, _scope, _validate
from ai_support.configuration_references import (
    _index,
    _integration_binding_authentication,
    _registry_correspondence,
)
from ai_support.configuration_source_capabilities import _check_source_capability_profiles
from ai_support.contracts import canonical_json, strict_json
from ai_support.db.transaction import tenant_transaction
from ai_support.deployment_control.configuration_inputs import (
    PUBLICATION_PROFILE,
    CanonicalRecord,
    closed,
    digest,
    hex_digest,
    identity,
    integer,
    require,
    timestamp,
)
from ai_support.deployment_control.configuration_publication import _head, _import
from ai_support.deployment_control.installation_database_io import validate_payload
from ai_support.domain import COOKIE, CurrentAuthorityError, Domain, fail
from ai_support.native_profiles.current_review import _decode, _transport
from ai_support.security import digest as session_digest

_PERMISSION = "project.knowledge.manage"


@dataclass(frozen=True, slots=True, repr=False)
class _Admission:
    domain: Domain
    tenant: str
    project: str
    principal: str
    session_hash: str

    @classmethod
    def capture(cls, domain, request, tenant, project):
        require(type(domain) is Domain and isinstance(request, Request))
        with domain.session_context(
            request, project, tenant, content=False, activity=False, _bounded=True
        ) as context:
            if _PERMISSION not in context.authority.project_permissions:
                fail(403)
            return cls(
                domain,
                tenant,
                project,
                context.authority.current_session.principal_id,
                session_digest(request.cookies.get(COOKIE, "")),
            )

    def check(self, connection):
        try:
            authority = self.domain.current_project_authority(
                connection, self.tenant, self.session_hash, self.project, content=False
            )
        except CurrentAuthorityError as error:
            fail(error.status)
        if _PERMISSION not in authority.project_permissions:
            fail(403)
        if authority.current_session.principal_id != self.principal:
            fail(404)

    def __reduce_ex__(self, protocol):
        raise TypeError("Source capability admission is not serializable")


@dataclass(frozen=True, slots=True, repr=False)
class _CurrentSourceCapability:
    """Detached metadata: never accepted by this reader as input authority."""

    metadata_bytes: bytes
    qualified_for_runtime: bool = field(default=False, init=False)

    @property
    def document(self):
        return strict_json(self.metadata_bytes)

    def __repr__(self):
        return "<CurrentSourceCapability redacted>"

    def __reduce_ex__(self, protocol):
        raise TypeError("Private source capability observations cannot be serialized")

    def __getstate__(self):
        raise TypeError("Private source capability observations cannot be serialized")


def _retained(imported, loader, *, deployment, environment, generation, recovery, schema):
    """Validate retained correspondence with the caller's one captured schema."""
    require(type(imported) is CanonicalRecord)
    transport = _transport(loader)
    public, record = transport["public"], imported.record
    require(
        type(record["schema_version"]) is int
        and record["schema_version"] == 1
        and record["deployment_id"] == deployment
        and record["environment_id"] == environment
        and record["recovery_generation"] == recovery
        and record["qualified_for_runtime"] is False
        and public["expected_deployment_id"] == deployment
        and public["expected_environment_id"] == environment
    )
    desired = strict_json(_decode(transport["bytes"]["raw_revision"]))
    _validate("DesiredConfigurationRevision", desired, schema)
    require(
        canonical_json(desired) == canonical_json(record["desired_revision"])
        and integer(desired["generation"]) == generation
        and desired["environment_id"] == environment
        and desired["repository_binding_id"] == public["expected_repository_binding_id"]
    )
    raw_payload = _decode(transport["bytes"]["raw_payload"])
    require(digest(raw_payload) == desired["configuration_digest"])
    profile = _payload(raw_payload, schema)
    repositories = profile["spec"]["configuration_repositories"]
    require(
        profile["metadata"]["name"] == deployment
        and len({row["binding_id"] for row in repositories}) == len(repositories)
        and sum(
            row["binding_id"] == desired["repository_binding_id"]
            and row["environment_id"] == environment
            for row in repositories
        )
        == 1
    )
    # The signature covered the original payload; only its retained reconstruction
    # adds these two existing envelope fields.
    reconstructed = strict_json(raw_payload)
    reconstructed["spec"]["configuration_digest"] = desired["configuration_digest"]
    reconstructed["spec"]["release_manifest_digest"] = record["release_manifest_digest"]
    require(digest(canonical_json(reconstructed)) == record["profile_sha256"])
    raw_manifest = _decode(transport["bytes"]["raw_manifest"])
    require(digest(raw_manifest) == record["release_manifest_digest"])
    manifest = strict_json(raw_manifest)
    _validate("ReleaseManifest", manifest, schema)
    return profile, manifest, _decode(transport["bytes"]["raw_registry"]), desired


def _activation(connection, deployment, environment, generation, imported, schema):
    row = connection.execute(
        "SELECT record,record_sha256,publication_id FROM aep.configuration_publication_activations "
        "WHERE deployment_id=%s AND environment_id=%s AND generation=%s",
        (deployment, environment, generation),
    ).fetchone()
    require(row is not None)
    receipt = CanonicalRecord(bytes(row[0]))
    require(receipt.digest == row[1])
    value = receipt.record
    closed(
        value,
        (
            "schema_version",
            "operation_id",
            "publication_id",
            "configuration_digest",
            "generation",
            "completion_sha256",
            "activation",
            "activated_at",
            "coverage_profile",
            "qualified_for_runtime",
        ),
    )
    activation = value["activation"]
    _validate("ConfigurationActivation", activation, schema)
    identity(value["operation_id"])
    identity(value["publication_id"])
    hex_digest(value["completion_sha256"])
    timestamp(value["activated_at"])
    record = imported.record
    require(
        type(value["schema_version"]) is int
        and value["schema_version"] == 1
        and value["publication_id"] == row[2]
        and integer(value["generation"]) == generation
        and value["coverage_profile"] == PUBLICATION_PROFILE
        and value["qualified_for_runtime"] is False
        and value["configuration_digest"] == record["desired_revision"]["configuration_digest"]
        and canonical_json(activation["desired_revision"])
        == canonical_json(record["desired_revision"])
        and activation["configuration_digest"] == value["configuration_digest"]
        and activation["release_manifest_digest"] == record["release_manifest_digest"]
        and activation["recovery_generation"] == record["recovery_generation"]
    )
    return receipt


def _declarations(profile, manifest, raw_registry, *, schema, scope, source_profile_id, corpus_id):
    registry, _, registry_sha, content_sha = _registry_correspondence(
        profile=profile, manifest=manifest, raw_registry=raw_registry, schema=schema
    )
    # Validate every source member before selecting, including unrelated projects.
    references = _check_source_capability_profiles(
        profile=profile, registry=registry, schema=schema, expected_environment_id=scope[2]
    )
    selected = [
        row
        for row in references
        if (row.tenant_id, row.application_project_id, row.environment_id) == scope
        and row.source_profile_id == source_profile_id
        and row.corpus_id == corpus_id
    ]
    if not selected:
        fail(404)
    require(len(selected) == 1)
    reference = selected[0]
    values = [
        row
        for row in registry["source_capability_profiles"]
        if digest(canonical_json(row)) == reference.scope_sha256
    ]
    require(len(values) == 1)
    value = values[0]
    integrations = _index(profile["spec"]["integration_profiles"], "profile_id")
    integration = integrations.get(value["integration_profile_id"])
    require(integration is not None)
    binding, authentication = _integration_binding_authentication(
        integration=integration,
        bindings=_index(profile["spec"]["services"], "binding_id"),
        authentication=_index(registry["authentication_profiles"], "profile_id"),
    )
    require(
        integration["transport"] == "rest"
        and integration["connection_id"] == value["connection_id"]
        and integration["identity_binding"] is not None
        and integration["identity_binding"]["identity_id"] == value["integration_identity_id"]
        and integration["authentication_profile_id"] == value["authentication_profile_id"]
        and integration["binding_id"] == value["destination_binding_id"]
        and integration["auth_profile"] == "github_app"
        and authentication["target"]
        == {"kind": "provider_api", "definition_id": value["provider_definition_id"]}
    )
    # A complete registry schema check above also covers every unselected native
    # declaration. No provider or CredentialConnection is called by this join.
    protocols = [
        row for row in registry["native_protocols"] if row["target"] == authentication["target"]
    ]
    require(len(protocols) == 1)
    protocol = protocols[0]
    require(
        protocol["transport"] == integration["transport"]
        and protocol["protocol_revision"] == integration["protocol_revision"]
        and integration["auth_profile"] in protocol["auth_profiles"]
        and binding["kind"] in protocol["service_kinds"]
    )
    return {
        "registry_sha256": registry_sha,
        "registry_content_sha256": content_sha,
        "scope_sha256": reference.scope_sha256,
        "source_profile_sha256": reference.source_profile_sha256,
        "integration_profile_id": value["integration_profile_id"],
        "integration_profile_sha256": digest(canonical_json(integration)),
        "connection_id": value["connection_id"],
        "integration_identity_id": value["integration_identity_id"],
        "identity_binding_sha256": digest(canonical_json(integration["identity_binding"])),
        "authentication_profile_id": value["authentication_profile_id"],
        "authentication_profile_sha256": digest(canonical_json(authentication)),
        "destination_binding_id": value["destination_binding_id"],
        "destination_binding_sha256": digest(canonical_json(binding)),
        "provider_definition_id": value["provider_definition_id"],
        "native_declaration_sha256": digest(canonical_json(protocol)),
    }


async def _observe(
    owner, *, domain, request, tenant_id, application_project_id, source_profile_id, corpus_id
):
    owner._local()
    require(type(domain) is Domain and isinstance(request, Request))
    original = validate_payload(strict_json(owner._lineage.payload_raw))
    original_identity = original["origin"]["identity"]
    deployment, environment = (
        original_identity["deployment_id"],
        original_identity["environment_id"],
    )
    scope = _scope(tenant_id, application_project_id, environment)
    require(type(source_profile_id) is str and type(corpus_id) is str)
    _scalars([source_profile_id, corpus_id])
    # Local packaged schema I/O precedes SQL locks; the imported receipt pins its
    # exact bytes, and Human admission must use the same schema interpretation.
    schema, _, raw_schema = _schemas()
    require(canonical_json(schema) == canonical_json(domain.registry.schema))
    require(original["binding"] == domain.pool.binding)

    def capture():
        owner._local()
        admission = _Admission.capture(domain, request, tenant_id, application_project_id)
        owner._local()
        require(original["binding"] == domain.pool.binding)
        with owner._original_transaction() as connection:
            require(
                connection.execute("SHOW transaction_isolation").fetchone() == ("read committed",)
            )

            def check():
                admission.check(connection)
                owner._local()

            with tenant_transaction(
                connection,
                tenant_id=tenant_id,
                application_project_id=application_project_id,
                principal_id="session-resolution",
            ):
                check()
                head = _head(connection, deployment, environment, lock=True)
                check()
                require(head is not None and head["active_generation"] is not None)
                generation = integer(head["active_generation"])
                recovery = connection.execute(
                    "SELECT recovery_generation FROM aep.local_platforms "
                    "WHERE deployment_id=%s AND environment_id=%s",
                    (deployment, environment),
                ).fetchone()
                check()
                require(recovery == (original_identity["recovery_generation"],))
                require(head["recovery_generation"] == recovery[0])
                imported, loader = _import(connection, deployment, environment, generation)
                check()
                require(imported.record["schema_sha256"] == digest(raw_schema))
                publication = _activation(
                    connection, deployment, environment, generation, imported, schema
                )
                check()
                profile, manifest, raw_registry, desired = _retained(
                    imported,
                    loader,
                    deployment=deployment,
                    environment=environment,
                    generation=generation,
                    recovery=recovery[0],
                    schema=schema,
                )
                declarations = _declarations(
                    profile,
                    manifest,
                    raw_registry,
                    schema=schema,
                    scope=scope,
                    source_profile_id=source_profile_id,
                    corpus_id=corpus_id,
                )
                check()
                result = _CurrentSourceCapability(
                    canonical_json(
                        {
                            "version": 1,
                            "kind": "current_source_capability_metadata",
                            "deployment_id": deployment,
                            "tenant_id": tenant_id,
                            "application_project_id": application_project_id,
                            "environment_id": environment,
                            "source_profile_id": source_profile_id,
                            "corpus_id": corpus_id,
                            "active_generation": generation,
                            "head_revision": integer(head["revision"]),
                            "publication_id": publication.record["publication_id"],
                            "publication_sha256": publication.digest,
                            "import_receipt_sha256": imported.digest,
                            "original_inputs_sha256": digest(loader.transport_bytes),
                            "installation_operation_id": original["origin"]["operation_id"],
                            "recovery_generation": recovery[0],
                            "configuration_digest": desired["configuration_digest"],
                            "commit_sha": desired["commit_sha"],
                            "repository_binding_id": desired["repository_binding_id"],
                            "release_manifest_digest": imported.record["release_manifest_digest"],
                            "schema_sha256": digest(raw_schema),
                            **declarations,
                            "qualified_for_runtime": False,
                        }
                    )
                )
                require(_head(connection, deployment, environment) == head)
                check()
                final_import, final_loader = _import(
                    connection, deployment, environment, generation
                )
                require(
                    final_import == imported
                    and final_loader.transport_bytes == loader.transport_bytes
                )
                check()
                require(
                    _activation(connection, deployment, environment, generation, imported, schema)
                    == publication
                )
                check()
                require(
                    connection.execute(
                        "SELECT recovery_generation FROM aep.local_platforms "
                        "WHERE deployment_id=%s AND environment_id=%s",
                        (deployment, environment),
                    ).fetchone()
                    == recovery
                )
                check()
            check()
        owner._local()
        require(_Admission.capture(domain, request, tenant_id, application_project_id) == admission)
        owner._local()
        return result

    await owner._refresh()
    result = await asyncio.to_thread(capture)
    owner._local()
    return result
