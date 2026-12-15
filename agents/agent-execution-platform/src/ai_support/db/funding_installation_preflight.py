"""Source-only comparison of the installed profile and Funding prerequisites.

Checks authenticated *content* joins only. No migration dispatch, database
connection, signed-installation claim or authority to adopt an existing ledger.
"""

from dataclasses import dataclass, field
from importlib.resources import files

from ai_support.contracts import canonical_json, strict_json
from ai_support.db.application_installation_migrations import _validate_inputs
from ai_support.deployment_control.allocation_current_custody_records import authority
from ai_support.deployment_control.domain_enrollment_authority import EnrollmentAuthorityRecord
from ai_support.deployment_control.installation_database_io import CONTROL_BYTES, validate_payload
from ai_support.domain_budgets.enrollment_records import EnrollmentCommand, digest, require
from ai_support.domain_budgets.model_call_schema import VERSIONS

# Reviewed, independent component sources in composition order. Never select
# an entrypoint from an observation or learn an expected digest from a target.
_SOURCES = {
    "amount": (
        (
            "domain_budgets/model_call_migration.py",
            "17518e1c52bd2a14c4bdd845f20de6e2a0d6563ce4e288f4efd99250e0a08737",
        ),
        (
            "domain_budgets/model_call_schema.py",
            "6c2cf303a1860fe1cdd17db3527159923f5c6633f55122a72e05d786050b6f97",
        ),
        (
            "domain_budgets/model_call_transitions.py",
            "ab92cd05946bb55cb2e4df3ba6739beaa56886c4b6e8b33250245d7000725901",
        ),
    ),
    "publication": (
        (
            "deployment_control/budget_allocation_schema.py",
            "d97e20c34b24f181d103e7dd01e29a4c983e1fc5166036193c9d253fa3019d0f",
        ),
    ),
    "gate": (
        (
            "deployment_control/allocation_current_custody_schema.py",
            "c61f7b50095bb2989340e5722f4069742eb5872a340c4e1b5f9adb82a031234f",
        ),
    ),
    "custody": (
        (
            "domain_budgets/custody_close_schema.py",
            "954c2da20c40bb2438a9515615d98fdd71afae61534adf64e19a7cbd3c8dbbf3",
        ),
    ),
    "comparison": (
        (
            "domain_budgets/funding_predecessor_catalog.py",
            "c9c6e425d4d672dab678e33ee4d122b1ea94df901cb44a92e5f56508802f9404",
        ),
        (
            "domain_budgets/funding_predecessor_schema.py",
            "23d96345eb8294009d825c53ccd56a82ff206751cc044649707551223f13bc0e",
        ),
    ),
}


@dataclass(frozen=True, slots=True, repr=False)
class _Predecessor:
    installed_profile: tuple[int, int]
    required_ordinary_version: int
    payload_sha256: str
    component_digests: tuple[tuple[str, str], ...]
    qualified_for_runtime: bool = field(default=False, init=False)


def _components():
    result = []
    package = files("ai_support")
    for stage, group in _SOURCES.items():
        inputs = []
        for path, expected in group:
            data = package.joinpath(path).read_bytes()
            require(digest(data) == expected, "funding_source_changed")
            inputs.append(dict(path=path, bytes=len(data), sha256=expected))
        result.append((stage, digest(canonical_json(inputs))))
    return tuple(result)


def _inspect_funding_inputs(
    *, raw_payload, application_context, raw_enrollment, raw_command, raw_joint
):
    """Identify verified inputs and the specific gap between disjoint profiles."""
    require(type(raw_payload) is bytes and 0 < len(raw_payload) <= CONTROL_BYTES)
    payload = validate_payload(strict_json(raw_payload, max_bytes=CONTROL_BYTES))
    require(canonical_json(payload) == raw_payload)
    _validate_inputs(payload, application_context)
    binding = payload["binding"]
    require(
        binding["database_name"] == "application_db"
        and binding["migration_ledger"] == "aep.application_migrations"
    )
    origin = payload["origin"]
    schema = payload["schema"]["origin"]
    command = EnrollmentCommand(raw_command)
    original = EnrollmentAuthorityRecord(raw_enrollment)
    record = original.record
    joint = authority(raw_joint)
    application = joint["domains"]["application_db"]
    require(
        record["domain"] == "application_db"
        and record["identity"] == origin["identity"] == joint["identity"]
        and record["original_authority_sha256"] == origin["original_authority_sha256"]
        and record["database_origin_sha256"] == digest(canonical_json(origin))
        and record["schema_origin_sha256"] == digest(canonical_json(schema))
        and record["binding_sha256"] == digest(canonical_json(binding))
        and record["journal_pin_sha256"]
        == joint["assembly"]["journal_pin_sha256"]
        == digest(canonical_json(payload["pin_record"]))
        and joint["assembly"]["installation_locator_sha256"]
        == digest(canonical_json(payload["pin_record"]["installation"]))
        and all(
            record[k] == joint[k]
            for k in ("window_id", "window_start", "window_end", "global_policy_sha256")
        ),
        "funding_installation_join",
    )
    request = command.record
    # Preserve the same separation enforced by the database, schema and
    # reservation owners even if a substitute recomputes every dependent hash.
    require(
        record["installation_operation_id"] not in (origin["operation_id"], schema["operation_id"])
        and joint["reservation_operation_id"]
        not in {
            request["operation_id"],
            *(domain["installation_operation_id"] for domain in joint["domains"].values()),
        },
        "funding_installation_join",
    )
    require(
        request["action"] == "enroll"
        and request["expected_revision"] == request["expected_fence"] == 0
        and request["enrollment_id"] == record["enrollment_id"]
        and request["authority_sha256"]
        == original.digest
        == application["enrollment_authority_sha256"]
        and command.digest == application["enrollment_command_sha256"]
        and all(application[k] == record[k] for k in application if k in record),
        "funding_installation_join",
    )
    profile = (schema["target_version"], schema["postconditions_version"])
    # A fresh M72 origin cannot stand for ordinary M73, or vice versa.
    require(profile == (72, 22) and VERSIONS["application_db"] == 73)
    return _Predecessor(profile, VERSIONS["application_db"], digest(raw_payload), _components())
