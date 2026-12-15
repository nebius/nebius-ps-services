"""Synthetic package preflight, no authenticated install or database."""

from copy import deepcopy
from hashlib import sha256
from importlib.resources import files

import pytest
from tests.fixtures.domain_enrollment import authority, command
from tests.fixtures.installation_schema import synthetic_application_context
from tests.unit.test_allocation_current_custody import authority as joint_original
from tests.unit.test_installation_database_io import payload as payload

from ai_support.contracts import canonical_json
from ai_support.db import funding_installation_preflight as preflight
from ai_support.deployment_control import allocation_current_custody_records as joint
from ai_support.deployment_control.domain_enrollment_authority import EnrollmentAuthorityRecord
from ai_support.domain_budgets.enrollment_records import digest


def checksum(value):
    return digest(canonical_json(value))


def package(payload):
    record = authority().record
    record.update(
        identity=payload["origin"]["identity"],
        original_authority_sha256=payload["origin"]["original_authority_sha256"],
        database_origin_sha256=checksum(payload["origin"]),
        schema_origin_sha256=checksum(payload["schema"]["origin"]),
        binding_sha256=checksum(payload["binding"]),
        journal_pin_sha256=checksum(payload["pin_record"]),
    )
    purpose = EnrollmentAuthorityRecord(canonical_json(record))
    cmd = command(purpose)
    pair = joint.authority(joint_original())
    for name in ("identity", "global_policy_sha256", "window_id", "window_start", "window_end"):
        pair[name] = record[name]
    pair["assembly"].update(
        journal_pin_sha256=record["journal_pin_sha256"],
        installation_locator_sha256=checksum(payload["pin_record"]["installation"]),
    )
    app = pair["domains"]["application_db"]
    app.update({k: v for k, v in record.items() if k in app})
    app.update(enrollment_authority_sha256=purpose.digest, enrollment_command_sha256=cmd.digest)
    return dict(
        raw_payload=canonical_json(payload),
        application_context=synthetic_application_context(payload),
        raw_enrollment=canonical_json(record),
        raw_command=cmd.canonical_bytes,
        raw_joint=canonical_json(pair),
    )


@pytest.mark.parametrize("alias", ["database", "schema", "enrollment", "application_db", "remote"])
def test_reused_operation_rejected_even_with_recomputed_links(payload, alias):
    installation = authority().record["installation_operation_id"]
    if alias == "database":
        payload["origin"]["operation_id"] = installation
        payload["schema"]["origin"]["database_origin_sha256"] = checksum(payload["origin"])
    elif alias == "schema":
        payload["schema"]["origin"]["operation_id"] = installation
    args = package(payload)
    pair = joint.authority(args["raw_joint"])
    if alias == "enrollment":
        pair["reservation_operation_id"] = command(authority()).record["operation_id"]
    elif alias == "application_db":
        pair["reservation_operation_id"] = installation
    elif alias == "remote":
        pair["reservation_operation_id"] = next(
            record["installation_operation_id"]
            for domain, record in pair["domains"].items()
            if domain != "application_db"
        )
    args["raw_joint"] = canonical_json(pair)
    with pytest.raises(ValueError):
        preflight._inspect_funding_inputs(**args)


def test_current_installation_is_only_a_packaged_predecessor(payload):
    before = deepcopy(payload)
    result = preflight._inspect_funding_inputs(**package(payload))
    assert result.installed_profile == (72, 22)
    assert result.required_ordinary_version == 73
    assert result.payload_sha256 == checksum(payload)
    # Derive the ordered component identities from package bytes independently
    # of the preflight's expected hashes and grouping.
    groups = {
        "amount": (
            "domain_budgets/model_call_migration.py",
            "domain_budgets/model_call_schema.py",
            "domain_budgets/model_call_transitions.py",
        ),
        "publication": ("deployment_control/budget_allocation_schema.py",),
        "gate": ("deployment_control/allocation_current_custody_schema.py",),
        "custody": ("domain_budgets/custody_close_schema.py",),
        "comparison": (
            "domain_budgets/funding_predecessor_catalog.py",
            "domain_budgets/funding_predecessor_schema.py",
        ),
    }
    expected = []
    for stage, paths in groups.items():
        manifest = []
        for path in paths:
            data = files("ai_support").joinpath(path).read_bytes()
            manifest.append(dict(path=path, bytes=len(data), sha256=sha256(data).hexdigest()))
        expected.append((stage, sha256(canonical_json(manifest)).hexdigest()))
    assert result.component_digests == tuple(expected)
    assert not result.qualified_for_runtime
    assert payload == before


@pytest.mark.parametrize(
    "field",
    [
        "identity",
        "enrollment_id",
        "installation_operation_id",
        "binding_sha256",
        "database_origin_sha256",
        "schema_origin_sha256",
        "journal_pin_sha256",
        "enrollment_authority_sha256",
        "enrollment_command_sha256",
        "original_authority_sha256",
        "locator",
    ],
)
def test_foreign_joint_or_recovery_refused(payload, field):
    args = package(payload)
    pair = joint.authority(args["raw_joint"])
    if field == "locator":
        pair["assembly"]["installation_locator_sha256"] = "9" * 64
    elif field == "identity":
        pair["identity"]["recovery_generation"] = "changed"
    else:
        pair["domains"]["application_db"][field] = (
            "other"
            if field == "enrollment_id"
            else "00000000-0000-0000-0000-000000000099"
            if field == "installation_operation_id"
            else "9" * 64
        )
    args["raw_joint"] = canonical_json(pair)
    with pytest.raises(ValueError):
        preflight._inspect_funding_inputs(**args)


@pytest.mark.parametrize(
    "fault",
    [
        "ordinary",
        "missing",
        "unit",
        "role",
        "ledger",
        "context",
        "command",
        "shape",
        "noncanonical",
        "origin",
    ],
)
def test_ordinary_or_substituted_inputs_never_qualify(payload, fault):
    args = package(payload)
    if fault == "ordinary":
        payload["schema"]["origin"]["target_version"] = 73
        payload["schema"]["units"].append(dict(version=73, checksum="4" * 64))
    if fault == "missing":
        payload["schema"]["units"].pop()
    if fault == "unit":
        payload["schema"]["units"][-1]["checksum"] = "9" * 64
    if fault == "role":
        payload["binding"]["runtime_role"] = "different"
    if fault == "ledger":
        payload["binding"]["migration_ledger"] = "aep.domain_migrations"
    if fault == "origin":
        payload["schema"]["origin"]["postconditions_version"] = 23
    if fault == "command":
        args["raw_command"] = command(authority(), operation_id="foreign").canonical_bytes
    if fault == "context":
        args["application_context"] = None
    if fault == "shape":
        payload["schema"]["units"][0]["version"] = True
    args["raw_payload"] = canonical_json(payload) + (b" " if fault == "noncanonical" else b"")
    with pytest.raises(ValueError):
        preflight._inspect_funding_inputs(**args)


@pytest.mark.parametrize("index", range(8))
def test_unregistered_component_source_drift(payload, monkeypatch, index):
    from pathlib import Path

    args = package(payload)
    selected = [name for group in preflight._SOURCES.values() for name, _ in group][index]
    original = Path.read_bytes

    def substitute(path):
        raw = original(path)
        return raw + b" " if str(path).endswith("/ai_support/" + selected) else raw

    monkeypatch.setattr(Path, "read_bytes", substitute)
    with pytest.raises(ValueError):
        preflight._inspect_funding_inputs(**args)
