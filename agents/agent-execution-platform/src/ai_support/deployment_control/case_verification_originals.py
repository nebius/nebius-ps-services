"""Derive Case inputs from original protected facts, never from a claimed digest.

This module also reconstructs historical bytes. A reconstructed record is data,
not TLS, installation, transaction or accounting authority.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass, fields
from pathlib import Path

from ai_support.cases.contracts import CaseWorkflowRegistration, _policy, load_case_intake_settings
from ai_support.contracts import canonical_json, strict_json

from .case_verification_records import (
    PROFILE,
    SCOPE,
    CaseVerificationFixture,
    CaseVerificationIssuer,
    CaseVerificationPlan,
    CaseVerificationSelector,
)
from .case_verification_schema import ORIGINAL_LIMIT
from .configuration_inputs import (
    CanonicalRecord,
    closed,
    digest,
    hex_digest,
    identity,
    integer,
    require,
    timestamp,
    utc,
)
from .configuration_publication import _read_imported_configuration
from .configuration_verification import _budget_identity
from .current_worker_inputs import parse_worker_inputs
from .current_worker_purposes import SEAL_GENERATION
from .current_worker_registration_records import parse_evidence
from .installation_intent_state import protected
from .registry import _clock
from .worker_registration_current import SELECT_BINDING, binding_record

INSTALL = Path("/run/aep/case-verification")
_TEMPLATE = (
    "fixture_manifest_id",
    "producer_artifact_id",
    "worker_registration_id",
    "observer_workload_id",
    "observer_sha256",
    "observer_config_sha256",
    "deadline_seconds",
    "expires_at",
    "budget_deadline",
    "max_tokens",
    "max_model_calls",
    "max_cost_microunits",
)
_DERIVED = {"configuration_digest", "release_manifest_digest", "policy_digest"}
_DECLARATION = {f.name for f in fields(CaseWorkflowRegistration)} - _DERIVED
_MIB = 1024**2


@dataclass(frozen=True, slots=True, repr=False)
class Originals:
    plan: CaseVerificationPlan
    original: CanonicalRecord
    template: bytes
    policy: bytes
    fence: int

    @property
    def context_sha256(self):
        return digest(canonical_json(self.original.record["issuer"]))


def _canonical(raw, limit=ORIGINAL_LIMIT):
    require(type(raw) is bytes and 0 < len(raw) <= limit)
    value = strict_json(raw, max_bytes=limit)
    require(canonical_json(value) == raw)
    return value


def _artifact(raw, kind, keys):
    value = closed(_canonical(raw), ("schema_version", "profile", "kind", "artifact_id", *keys))
    require(
        integer(value["schema_version"]) == 1
        and value["profile"] == PROFILE
        and value["kind"] == kind
    )
    identity(value["artifact_id"])
    return value


def _template(raw):
    value = _artifact(raw, "case-fixture-template", _TEMPLATE)
    for name in _TEMPLATE[:4]:
        identity(value[name])
    for name in ("observer_sha256", "observer_config_sha256"):
        hex_digest(value[name])
    require(integer(value["deadline_seconds"]) <= 60)
    integer(value["max_tokens"])
    require(integer(value["max_model_calls"]) <= 10000)
    integer(value["max_cost_microunits"], 0)
    require(timestamp(value["budget_deadline"]) <= timestamp(value["expires_at"]))
    return value


def _member(entries, digests, artifact_id, raw):
    rows = [x for x in entries if x["artifact_id"] == artifact_id]
    require(len(rows) == 1 and rows[0]["kind"] == "policy" and rows[0]["digest_kind"] == "blob")
    require(rows[0]["digest"] == digest(raw) and digests.count(digest(raw)) == 1)


def _check_fixture(selector, fixture):
    checked = CaseVerificationFixture.from_record(fixture)
    require(
        all(
            selector[k] == fixture[k]
            for k in (*SCOPE, "fixture_manifest_id", "registration_digest")
        )
    )
    require(selector["fixture_manifest_sha256"] == checked.digest, "case_fixture_changed")


def _descriptor(scope, name, raw, version):
    return {
        "artifact_id": name,
        **{k: scope[k] for k in SCOPE[2:]},
        "object_version": version,
        "sha256": digest(raw),
        "bytes": len(raw),
        "media_type": "application/json",
        "classification": "internal",
        "lineage_id": scope["operation_id"],
    }


def _release(imported, selector):
    """Rejoin the immutable verified import, desired review and actual signed manifest."""
    record = imported.record
    require(digest(imported.canonical_bytes) == selector["expected_import_sha256"])
    require(all(record[k] == selector[k] for k in SCOPE[:2]))
    source = _canonical(imported.loader_inputs.transport_bytes, 32 * _MIB)

    def read(key):
        encoded = source["bytes"][key]
        raw = base64.b64decode(encoded, validate=True)
        require(0 < len(raw) <= _MIB and base64.b64encode(raw).decode("ascii") == encoded)
        return raw

    desired, review = record["desired_revision"], record["review_evidence"]
    require(canonical_json(desired) == read("raw_revision"))
    require(review["review_status"] == "approved" and review["source"] == "direct_git")
    require(
        all(
            desired[k] == review[k]
            for k in (
                "review_evidence_id",
                "configuration_digest",
                "commit_sha",
                "repository_binding_id",
                "environment_id",
            )
        )
    )
    require(desired["environment_id"] == selector["environment_id"])
    require(digest(read("raw_payload")) == desired["configuration_digest"])
    require(digest(imported.profile_bytes) == record["profile_sha256"])
    require(read("raw_registry") == imported.registry_bytes)
    manifest = read("raw_manifest")
    require(digest(manifest) == record["release_manifest_digest"])
    policy = read("raw_tenant_budget_policy")
    require(digest(policy) == record["policy_sha256"])
    selected = _canonical(policy, _MIB)
    require(all(selected[k] == selector[k] for k in ("deployment_id", "tenant_id")))
    return manifest, policy


def _registration(imported, selector, producer, template, manifest):
    value = _artifact(producer, "case-producer-profile", ("registration",))
    require(value["artifact_id"] == template["producer_artifact_id"] != template["artifact_id"])
    declarations = closed(value["registration"], _DECLARATION)
    require(all(selector[k] == declarations[k] for k in SCOPE))
    record = imported.record
    entries = _canonical(manifest, _MIB)["artifacts"]
    for row in (value, template):
        _member(entries, record["payload_digests"], row["artifact_id"], canonical_json(row))
    registry = _canonical(imported.registry_bytes, _MIB)
    profile = _canonical(imported.profile_bytes, _MIB)
    registry_digest = digest(
        canonical_json({k: v for k, v in registry.items() if k not in {"digest", "signature_ref"}})
    )
    require(registry["digest"] == profile["spec"]["policy_bundle_digest"] == registry_digest)
    carriers = [x for x in entries if x["digest"] == digest(imported.registry_bytes)]
    require(len(carriers) == 1 and carriers[0]["catalog_id"] == "policy:aep-policy")
    _member(entries, record["payload_digests"], carriers[0]["artifact_id"], imported.registry_bytes)
    matches = [x for x in registry["policies"] if x["policy_id"] == declarations["policy_id"]]
    require(len(matches) == 1)
    registration = {
        **declarations,
        "configuration_digest": record["desired_revision"]["configuration_digest"],
        "release_manifest_digest": record["release_manifest_digest"],
        "policy_digest": matches[0]["digest"],
    }
    settings = load_case_intake_settings(
        {"schema_version": 1, "registrations": [registration]}, profile, selector["environment_id"]
    )
    checked = settings.registrations[0]
    _policy(checked, matches[0])
    require(checked.digest == selector["registration_digest"])
    return registration


def _worker(data, registration, recovery, template, issuer):
    enrollment = data["enrollment"]
    enrollment_raw = canonical_json(enrollment)
    worker = parse_worker_inputs(enrollment_raw)
    proof = parse_evidence(canonical_json(data["evidence"]), enrollment=enrollment_raw).as_dict()
    require(
        worker.purpose == SEAL_GENERATION
        and worker.registration_id == template["worker_registration_id"]
    )
    require(worker.recovery_generation == recovery)
    require(
        all(
            enrollment[k] == registration[k]
            for k in (
                *SCOPE,
                "release_manifest_digest",
                "configuration_digest",
                "temporal_namespace",
                "worker_deployment_name",
                "worker_build_id",
            )
        )
    )
    config = closed(
        data["observer_config"],
        (
            "namespace",
            "deployment",
            "build",
            "worker",
            "observer",
            "address",
            "server",
            "client_sha256",
            "ca_sha256",
            "peer_sha256",
        ),
    )
    require(digest(canonical_json(config)) == template["observer_config_sha256"])
    require(config["observer"] == template["observer_workload_id"])
    require(
        (config["namespace"], config["deployment"], config["build"])
        == (worker.temporal_namespace, worker.worker_deployment_name, worker.worker_build_id)
    )
    for key in ("client_sha256", "ca_sha256", "peer_sha256"):
        hex_digest(config[key])
    require(len({identity(config["worker"]), config["observer"], issuer["instance_id"]}) == 3)
    require(issuer["instance_id"] != worker.pod.uid)
    policy = closed(
        data["temporal_policy"],
        ("schema_version", "policy_id", "deployment_id", "environment_id", "bindings"),
    )
    require(
        integer(policy["schema_version"]) == 1
        and all(policy[k] == registration[k] for k in SCOPE[:2])
    )
    bindings = policy["bindings"]
    require(type(bindings) is list and 2 <= len(bindings) <= 1024)
    for field in ("workload_id", "certificate_sha256", "san"):
        require(len({canonical_json(b[field]) for b in bindings}) == len(bindings))
    mapped = {b["workload_id"]: b for b in bindings}
    for role in ("worker", "observer"):
        require(config[role] in mapped)
        binding = mapped[config[role]]
        require(binding["role"] == role and binding["namespace"] == worker.temporal_namespace)
    poller = mapped[config["worker"]]
    require(mapped[config["observer"]]["certificate_sha256"] == config["client_sha256"])
    require(poller["worker_deployment_name"] == worker.worker_deployment_name)
    require(poller["worker_build_id"] == worker.worker_build_id)
    require(poller["release_digest"] == worker.release_manifest_digest)
    require(
        len({proof["certificate_sha256"], issuer["certificate_sha256"], config["client_sha256"]})
        == 3
    )
    require(
        hex_digest(poller["certificate_sha256"])
        not in (issuer["certificate_sha256"], config["client_sha256"])
    )
    return worker


def derive(imported, selector, issuer, data):
    """Acyclic derivation. This is also the historical, clock-free reconstruction."""
    CaseVerificationSelector.from_record(selector)
    CaseVerificationIssuer.from_record(issuer)
    require(issuer["revision"] == 1)
    closed(
        data,
        ("producer", "template", "temporal_policy", "observer_config", "enrollment", "evidence"),
    )
    raw_template = canonical_json(data["template"])
    template = _template(raw_template)
    manifest, policy = _release(imported, selector)
    registration = _registration(
        imported, selector, canonical_json(data["producer"]), template, manifest
    )
    record = imported.record
    worker = _worker(data, registration, record["recovery_generation"], template, issuer)
    require(timestamp(template["expires_at"]) <= worker.expires_at)
    fixture = {
        "schema_version": 1,
        "profile": PROFILE,
        **{k: registration[k] for k in SCOPE},
        "registration_digest": digest(canonical_json(registration)),
        "worker_registration_revision": 1,
        "worker_enrollment_sha256": digest(canonical_json(data["enrollment"])),
        "worker_registration_evidence_sha256": digest(canonical_json(data["evidence"])),
        "temporal_policy_artifact": _descriptor(
            selector,
            "temporal-policy",
            canonical_json(data["temporal_policy"]),
            data["temporal_policy"]["policy_id"],
        ),
        "installed_release_artifact": _descriptor(
            selector, "installed-release", manifest, digest(manifest)
        ),
        **{
            k: template[k]
            for k in (
                "fixture_manifest_id",
                "worker_registration_id",
                "observer_workload_id",
                "deadline_seconds",
            )
        },
    }
    _check_fixture(selector, fixture)
    root = _budget_identity(strict_json(policy), selector["environment_id"])
    # The reservation is part of the plan, so it cannot depend on the plan hash.
    reservation = "reservation:" + digest(
        canonical_json(
            [PROFILE, root, selector["operation_id"], selector["fixture_manifest_sha256"]]
        )
    )
    budget = {
        "root_ledger_id": root,
        "reservation_id": reservation,
        "currency": "USD",
        "deadline": template["budget_deadline"],
        "max_children": 0,
        "max_parallel_children": 0,
        "max_model_steps": 1,
        "max_tool_calls": 1,
        **{k: template[k] for k in ("max_tokens", "max_model_calls", "max_cost_microunits")},
    }
    plan = CaseVerificationPlan.from_record(
        {
            "schema_version": 1,
            "profile": PROFILE,
            "selector": selector,
            "issuer": issuer,
            "fixture": fixture,
            "desired_generation": record["desired_revision"]["generation"],
            "recovery_generation": record["recovery_generation"],
            "import_sha256": digest(imported.canonical_bytes),
            "expires_at": template["expires_at"],
            "budget": budget,
        }
    )
    raw = canonical_json(
        {
            "schema_version": 1,
            "issuer": issuer,
            "fixture": fixture,
            "registration": registration,
            "data": data,
        }
    )
    require(len(raw) <= ORIGINAL_LIMIT and len(plan.canonical_bytes) <= 65536)
    return Originals(plan, CanonicalRecord(raw), raw_template, policy, integer(record["fence"]))


def _current_issuer(connection, peer, key):
    row = connection.execute(
        "SELECT registration_id,revision,instance_id,expires_at FROM aep.lifecycle_registrations "
        "WHERE deployment_id=%s AND environment_id=%s AND certificate_sha256=%s AND "
        "service_role='lifecycle-jobs' AND certificate_not_before=%s AND certificate_not_after=%s "
        "AND revision=1 AND revoked_at IS NULL AND registered_at<=clock_timestamp() "
        "AND certificate_not_before<=clock_timestamp() AND clock_timestamp()<expires_at "
        "AND expires_at<=certificate_not_after FOR SHARE",
        (*key, peer.fingerprint, peer.not_before, peer.not_after),
    ).fetchall()
    require(len(row) == 1, "case_issuer_unavailable")
    registration, revision, instance, expires = row[0]
    require(
        peer.not_before <= _clock(connection) < expires <= peer.not_after, "case_issuer_expired"
    )
    return CaseVerificationIssuer.from_record(
        {
            "registration_id": registration,
            "revision": revision,
            "instance_id": instance,
            "certificate_sha256": peer.fingerprint,
            "deployment_id": key[0],
            "environment_id": key[1],
            "expires_at": utc(expires),
        }
    ).record


def _check_import_head(record, head):
    require(record["desired_revision"]["generation"] == head["desired_generation"])
    for key in ("recovery_generation", "policy_sha256", "fence"):
        require(record[key] == head[key])


def current(phase):
    from .case_verification import _check_phase

    _check_phase(phase)
    connection, selector, key = phase.connection, phase.selector, phase.key
    issuer = _current_issuer(connection, phase.invocation.leaf, key)
    phase.check()
    imported = _read_imported_configuration(
        connection,
        deployment_id=key[0],
        environment_id=key[1],
        generation=phase.head["desired_generation"],
    )
    _check_import_head(imported.record, phase.head)
    phase.check()
    data = {
        name: _canonical(protected(INSTALL / file, ORIGINAL_LIMIT))
        for name, file in (
            ("producer", "producer.json"),
            ("template", "fixture.json"),
            ("temporal_policy", "temporal-policy.json"),
            ("observer_config", "observer.json"),
        )
    }
    template = _template(canonical_json(data["template"]))
    row = connection.execute(
        SELECT_BINDING
        + "WHERE r.registration_id=%s AND r.deployment_id=%s AND r.environment_id=%s FOR SHARE OF r,b",
        (template["worker_registration_id"], *key),
    ).fetchone()
    require(row is not None and row[6] == 1 and row[11] is None)
    enrollment, evidence = binding_record(row)
    data.update(enrollment=enrollment.as_dict(), evidence=evidence.as_dict())
    phase.check()
    original = derive(imported, selector, issuer, data)
    now = _clock(connection)
    require(row[7] <= row[9] <= now < row[10] <= row[8])
    require(now < timestamp(original.plan.record["budget"]["deadline"]))
    require(
        _current_issuer(connection, phase.invocation.leaf, key) == issuer, "case_issuer_changed"
    )
    phase.check()
    return original


def _retain(phase, original):
    from .case_verification import _check_phase

    _check_phase(phase)
    connection = phase.connection
    p = original.plan.record
    k = tuple(p["selector"][field] for field in (*SCOPE[:2], "operation_id"))
    prior = connection.execute(
        "SELECT p.record,p.record_sha256,p.template_bytes,p.template_sha256,p.context_sha256,p.import_sha256,p.generation,"
        "o.record,o.record_sha256 FROM aep.configuration_verification_plans p "
        "LEFT JOIN aep.configuration_case_verification_originals o USING(deployment_id,environment_id,operation_id) "
        "WHERE p.deployment_id=%s AND p.environment_id=%s AND p.operation_id=%s",
        k,
    ).fetchone()
    facts = (
        original.plan.canonical_bytes,
        original.plan.digest,
        original.template,
        digest(original.template),
        original.context_sha256,
        p["import_sha256"],
        p["desired_generation"],
        original.original.canonical_bytes,
        original.original.digest,
    )
    if prior is not None:
        require(prior == facts, "case_verification_original_changed")
        return
    connection.execute(
        "INSERT INTO aep.configuration_verification_plans(deployment_id,environment_id,operation_id,record,record_sha256,"
        "template_bytes,template_sha256,context_sha256,import_sha256,generation) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (*k, *facts[:7]),
    )
    connection.execute(
        "INSERT INTO aep.configuration_case_verification_originals(deployment_id,environment_id,operation_id,record,record_sha256) "
        "VALUES(%s,%s,%s,%s,%s)",
        (*k, *facts[7:]),
    )
