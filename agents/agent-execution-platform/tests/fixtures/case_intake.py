"""Declared prior C10/source outputs; never seeds a Case or command journal."""

from __future__ import annotations

import copy
import json
import os
import signal
import socket
import subprocess
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from psycopg import sql
from psycopg.types.json import Jsonb

from ai_support.cases.authority import sha
from ai_support.cases.contracts import CaseWorkflowRegistration, load_case_intake_settings
from ai_support.contracts import canonical_json

ROOT = Path(__file__).resolve().parents[2]


def predecessor_records(
    *,
    tenant="tenant-case",
    project="project-case",
    person="person-case",
    group="audience-case",
    epoch=3,
    principal_revision=2,
    recovery="recovery-test",
    now=None,
):
    now = datetime.now(UTC) if now is None else now
    samples = json.loads((ROOT / "docs/contracts/fixtures/domain.json").read_text())["fixtures"]

    def example(name):
        return copy.deepcopy(
            next(
                row["value"]
                for row in samples
                if row["definition"] == name and row["expected_valid"]
            )
        )

    profile, policy, source = (
        example(n) for n in ("DeploymentProfile", "PolicyProfile", "SourceProfile")
    )
    profile["spec"]["objectives"]["max_case_seconds"] = 3600
    policy["max_case_seconds"] = 1800
    policy["max_entitlement_age_seconds"] = 300
    source.update(
        tenant_id=tenant,
        application_project_id=project,
        max_acl_age_seconds=300,
        allowed_corpora=["case-corpus"],
    )
    policy["allowed_source_profile_ids"] = [source["source_profile_id"]]
    policy["allowed_classifications"] = [source["classification"]]
    environment = profile["spec"]["configuration_repositories"][0]["environment_id"]
    registration = {
        "registration_id": "case-registration",
        "tenant_id": tenant,
        "application_project_id": project,
        "environment_id": environment,
        "deployment_id": profile["metadata"]["name"],
        "revision": 1,
        "configuration_digest": profile["spec"]["configuration_digest"],
        "release_manifest_digest": profile["spec"]["release_manifest_digest"],
        "policy_id": policy["policy_id"],
        "policy_digest": policy["digest"],
        "intake_audience_id": group,
        "temporal_namespace": "case-application",
        "worker_deployment_name": "case-workers",
        "worker_build_id": "qualified-fixture-build",
        "start_intent_ttl_seconds": 120,
        "max_pending_commands": 100,
        "reserved_control_commands": 10,
        "max_pending_command_bytes": 1048576,
        "reserved_control_bytes": 65536,
    }
    settings = {"schema_version": 1, "registrations": [registration]}
    activation, verification = (
        example(n) for n in ("ConfigurationActivation", "ConfigurationVerificationEvidence")
    )
    activation.update(
        configuration_digest=registration["configuration_digest"],
        release_manifest_digest=registration["release_manifest_digest"],
        recovery_generation=recovery,
    )
    activation["desired_revision"].update(
        environment_id=environment, configuration_digest=registration["configuration_digest"]
    )
    verification.update(
        deployment_id=registration["deployment_id"],
        environment_id=environment,
        configuration_digest=registration["configuration_digest"],
        release_manifest_digest=registration["release_manifest_digest"],
        recovery_generation=recovery,
        verification_id=activation["verification_id"],
        deployment_lock_id=activation["deployment_lock_id"],
        desired_generation=activation["desired_revision"]["generation"],
        status="succeeded",
        cleanup_status="quiescent",
        tenant_ids=[tenant],
        target_scope_ids=[project],
        completed_at=(now - timedelta(seconds=1)).isoformat(),
    )
    evidence = example("Artifact")
    evidence.update(
        tenant_id=tenant,
        application_project_id=project,
        artifact_id=verification["independent_evidence_artifact_id"],
    )
    bundle = example("RegistryBundle")
    bundle.update(policies=[policy], sources=[source])
    bundle["digest"] = sha(
        {k: v for k, v in bundle.items() if k not in {"digest", "signature_ref"}}
    )
    observed = {
        "schema_version": 1,
        "observation_id": "case-observation",
        "registration": registration,
        "registration_digest": CaseWorkflowRegistration.from_mapping(registration).digest,
        "activation": activation,
        "registry_bundle": bundle,
        "registry_sha256": sha(bundle),
        "registry_artifact_id": "policy-registry",
        "verification": verification,
        "verification_artifact": evidence,
        "registered_at": now.isoformat(),
    }
    head = {
        "schema_version": 1,
        "tenant_id": tenant,
        "application_project_id": project,
        "deployment_id": registration["deployment_id"],
        "environment_id": environment,
        "revision": 1,
        "recovery_generation": recovery,
        "observation_id": observed["observation_id"],
        "observation_digest": sha(observed),
        "updated_at": now.isoformat(),
    }
    audience = {
        "schema_version": 1,
        "tenant_id": tenant,
        "application_project_id": project,
        "output_audience_id": group,
        "revision": 1,
        "group_revision": 1,
        "tenant_authorization_revision": epoch,
        "recovery_generation": recovery,
        "members": [
            {
                "principal_id": person,
                "membership_revision": 1,
                "principal_authorization_revision": principal_revision,
            }
        ],
        "observed_at": now.isoformat(),
    }
    reference = {
        "issuer_id": "application-source",
        "domain": "application",
        "tenant_id": tenant,
        "application_project_id": project,
        "object_id": "ticket-source",
        "revision_id": "revision-one",
        "content_digest": "a" * 64,
        "authorization_dependency_id": "source-acl",
        "authorization_epoch": 17,
        "recorded_from_seq": 1,
        "recovery_generation": "source-recovery",
    }
    binding = {
        "schema_version": 1,
        "source_binding_id": "case-source",
        "tenant_id": tenant,
        "application_project_id": project,
        "revision": 1,
        "source_profile_id": source["source_profile_id"],
        "source_profile_digest": sha(source),
        "source_reference": reference,
        "output_audience_id": group,
        "authorization_epoch": epoch,
        "recovery_generation": recovery,
        "revoked_at": None,
    }
    grant = {
        "schema_version": 1,
        "tenant_id": tenant,
        "application_project_id": project,
        "revision": 1,
        "source_binding_id": binding["source_binding_id"],
        "source_binding_revision": 1,
        "source_binding_digest": sha(binding),
        "subject": {
            "kind": "principal",
            "principal_id": person,
            "principal_authorization_revision": principal_revision,
        },
        "source_profile_digest": sha(source),
        "source_reference_digest": sha(reference),
        "connection_id": source["connection_id"],
        "connection_generation": 1,
        "connection_authorization_generation": 1,
        "entitlement_resolver_id": source["entitlement_resolver_id"],
        "capability_manifest_digest": source["capability_manifest_digest"],
        "corpus_id": "case-corpus",
        "tenant_authorization_revision": epoch,
        "recovery_generation": recovery,
        "checked_at": now.isoformat(),
        "expires_at": (now + timedelta(minutes=5)).isoformat(),
        "evidence_artifact": {**evidence, "artifact_id": "source-acl-evidence"},
        "member_grants": [],
        "revoked_at": None,
    }
    audience_grant = {
        **copy.deepcopy(grant),
        "subject": {
            "kind": "audience",
            "output_audience_id": group,
            "audience_projection_digest": sha(audience),
        },
        "member_grants": [
            {"principal_id": person, "projection_revision": 1, "projection_digest": sha(grant)}
        ],
    }
    return {
        "settings": settings,
        "deployment_profile": profile,
        "environment_id": environment,
        "parsed_settings": load_case_intake_settings(settings, profile, environment),
        "observation": observed,
        "head": head,
        "audience": audience,
        "binding": binding,
        "principal_grant": grant,
        "audience_grant": audience_grant,
        "policy": policy,
        "source": source,
    }


def refresh_audience(protocol, scoped):
    """Declared identity-owner fixture publication, not a production publisher."""
    value = copy.deepcopy(protocol.case_records["audience"])
    value["revision"] += 1
    with protocol.database.connect() as db:
        scoped(db, protocol)
        value["tenant_authorization_revision"] = db.execute(
            "SELECT authorization_revision FROM aep.tenants WHERE tenant_id=%s FOR UPDATE",
            (protocol.tenant,),
        ).fetchone()[0]
        value["group_revision"] = db.execute(
            "SELECT revision FROM aep.groups WHERE tenant_id=%s AND application_project_id=%s AND group_id=%s",
            (protocol.tenant, protocol.project, value["output_audience_id"]),
        ).fetchone()[0]
        members = db.execute(
            "SELECT m.user_id,m.revision,p.authorization_revision FROM aep.group_memberships m "
            "JOIN aep.principals p ON p.tenant_id=m.tenant_id AND p.principal_id=m.user_id "
            "WHERE m.tenant_id=%s AND m.group_id=%s ORDER BY m.user_id",
            (protocol.tenant, value["output_audience_id"]),
        ).fetchall()
        assert 1 <= len(members) <= 100
        value["members"] = [
            dict(
                zip(
                    ("principal_id", "membership_revision", "principal_authorization_revision"),
                    row,
                    strict=True,
                )
            )
            for row in members
        ]
        value["observed_at"] = datetime.now(UTC).isoformat()
        publish_record(db, "case_audience_projections", value, replace=True)
    protocol.case_records["audience"] = value


def publish_record(db, table, value, *, replace=False):
    """Privileged declared predecessor setup, not a product publisher proof."""
    registration = value.get("registration", value)
    columns = {
        "tenant_id": registration["tenant_id"],
        "application_project_id": registration["application_project_id"],
    }
    keys = {
        "case_registration_observations": ("observation_id", "registration_id"),
        "case_registration_heads": (
            "deployment_id",
            "environment_id",
            "observation_id",
            "observation_digest",
        ),
        "case_audience_projections": ("output_audience_id",),
        "case_source_bindings": ("source_binding_id",),
        "case_source_grants": ("source_binding_id",),
    }[table]
    for key in keys:
        columns[key] = registration[key] if key == "registration_id" else value[key]
    if table == "case_source_grants":
        columns["subject_kind"] = value["subject"]["kind"]
        columns["subject_id"] = value["subject"].get(
            "principal_id", value["subject"].get("output_audience_id")
        )
    columns.update(
        revision=registration["revision"],
        record=Jsonb(value),
        canonical_bytes=canonical_json(value),
        record_digest=sha(value),
    )
    if replace:
        primary = [
            key
            for key in columns
            if key
            not in {
                "revision",
                "record",
                "canonical_bytes",
                "record_digest",
                "observation_id",
                "observation_digest",
            }
        ]
        update = [key for key in columns if key not in primary]
        db.execute(
            sql.SQL("UPDATE aep.{} SET {} WHERE {}").format(
                sql.Identifier(table),
                sql.SQL(",").join(sql.SQL("{}=%s").format(sql.Identifier(k)) for k in update),
                sql.SQL(" AND ").join(sql.SQL("{}=%s").format(sql.Identifier(k)) for k in primary),
            ),
            [columns[k] for k in update + primary],
        )
    else:
        db.execute(
            sql.SQL("INSERT INTO aep.{} ({}) VALUES({})").format(
                sql.Identifier(table),
                sql.SQL(",").join(map(sql.Identifier, columns)),
                sql.SQL(",").join(sql.Placeholder() for _ in columns),
            ),
            list(columns.values()),
        )


def restart(protocol, fixture, *, settings_changes=None):
    """Same owned TLS endpoint/runtime; change protected setup only when declared."""
    cookies = protocol.client.cookies
    protocol.client.close()
    protocol.client = None
    os.killpg(protocol.server.pid, signal.SIGTERM)
    assert protocol.server.wait(timeout=10) in (0, -signal.SIGTERM)
    protocol.server = None
    config = copy.deepcopy(protocol.case_config)
    config["settings"].update(settings_changes or {})
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", urlsplit(protocol.origin).port))
        listener.listen()
        config["listener_fd"] = listener.fileno()
        path = protocol.directory / ("case-startup-" + str(time.monotonic_ns()) + ".json")
        fixture.protected_file(path, json.dumps(config).encode())
        command, env = fixture.protocol_process(path)
        protocol.server = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            pass_fds=(listener.fileno(),),
            start_new_session=True,
            env=env,
        )
    protocol.case_config = config
    protocol.client = httpx.Client(
        base_url=protocol.origin,
        verify=protocol.context,
        cookies=cookies,
        trust_env=False,
        follow_redirects=False,
        timeout=10,
    )
    deadline = time.monotonic() + 15
    while True:
        assert protocol.server.poll() is None
        try:
            result = protocol.client.get(
                "/v1/session", params={"application_project_id": protocol.project}
            )
            assert result.status_code == 200
            protocol.session = result.json()
            return
        except httpx.TransportError:
            assert time.monotonic() < deadline
            time.sleep(0.02)


def prepare(protocol, fixture, scoped):
    """Install only declared predecessor records before any Case HTTP action."""
    config = json.loads((protocol.directory / "server.json").read_text())
    recovery = json.loads(Path(config["settings"]["recovery_generation_file"]).read_text())[
        "recovery_generation"
    ]
    with protocol.database.connect() as db:
        scoped(db, protocol)
        group = db.execute(
            "SELECT group_id FROM aep.groups WHERE tenant_id=%s AND application_project_id=%s",
            (protocol.tenant, protocol.project),
        ).fetchone()[0]
        principal_revision = db.execute(
            "SELECT authorization_revision FROM aep.principals WHERE tenant_id=%s AND principal_id=%s",
            (protocol.tenant, protocol.person),
        ).fetchone()[0]
        records = predecessor_records(
            tenant=protocol.tenant,
            project=protocol.project,
            person=protocol.person,
            group=group,
            epoch=protocol.session["authorization_revision"],
            principal_revision=principal_revision,
            recovery=recovery,
        )
        for table, key in (
            ("case_registration_observations", "observation"),
            ("case_registration_heads", "head"),
            ("case_audience_projections", "audience"),
            ("case_source_bindings", "binding"),
            ("case_source_grants", "principal_grant"),
            ("case_source_grants", "audience_grant"),
        ):
            publish_record(db, table, records[key])
        for table in (
            "cases",
            "case_messages",
            "case_intakes",
            "case_fences",
            "workflow_bindings",
            "commands",
            "command_inputs",
            "command_handoffs",
        ):
            assert db.execute(
                sql.SQL("SELECT count(*) FROM aep.{} WHERE tenant_id=%s").format(
                    sql.Identifier(table)
                ),
                (protocol.tenant,),
            ).fetchone() == (0,)
    records["deployment_profile"]["spec"]["public_origin"] = protocol.origin
    protocol.case_config = config
    protocol.case_records = records
    restart(
        protocol,
        fixture,
        settings_changes={
            "case_intake": records["settings"],
            "deployment_profile": records["deployment_profile"],
            "environment_id": records["environment_id"],
        },
    )
