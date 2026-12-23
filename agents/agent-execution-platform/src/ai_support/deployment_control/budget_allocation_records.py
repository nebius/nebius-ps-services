"""Closed allocation metadata, without custody, current permission or spending."""

import re
import uuid
from dataclasses import dataclass
from datetime import datetime

from ai_support.contracts import canonical_json, strict_json
from ai_support.domain_budgets.inputs import DEADLINE

from . import budget_allocation_authority as observation
from .budget_allocation_authority import (
    BudgetAllocationError,
    _closed,
    _nat,
    _require,
    _sha,
    _text,
    _utc6,
)
from .configuration_inputs import digest

DOMAINS = ("application_db", "knowledge_db", "memory_db")
ACTIONS = ("register", "publish", "bind_verification", "revoke")
LIMITS = dict(
    purpose=1048576,
    command=8192,
    registration=32768,
    head=8192,
    publication=32768,
    verification=32768,
    receipt=8192,
)
SLOTS = dict(authority=1114112, head=16384, publication=36864, verification=36864, operation=20480)
METADATA_LIMIT = 64 * 1024 * 1024
TERMINAL_RESERVE = 65536
PURPOSE_FILE = "budget-allocation-publisher-authority.json"
PURPOSE_LITERALS = dict(
    format="aep.installation-budget-allocation-publisher.v1",
    purpose="c10-allocation-publication-v1",
    profile="c10-application-allocation-v1",
)
FIELDS = {
    "command": "format action operation_id authority_sha256 expected_revision expected_fence subject",
    "registration": "format deployment_id authority_sha256 registration_operation_id request_sha256 accounting source_accounting_sha256 registered_at",
    "head": "format deployment_id authority_sha256 revision fence state publication_revision publication_sha256 terminal_operation_id",
    "publication": "format deployment_id publication_id revision operation_id request_sha256 previous_publication_sha256 authority_sha256 origin tenant_id domain policy_id policy_revision policy_sha256 global_policy_sha256 window_id window_start window_end recovery_generation allocation_fence allocated_vector allocation_original_sha256 review_import accounting source_accounting_sha256 published_at",
    "verification": "format deployment_id environment_id tenant_id application_project_id allocation_operation_id request_sha256 operation_id verification_id c10_reservation_id import_sha256 template_sha256 plan_sha256 outer_grant_sha256 inner_grant_sha256 publication_revision publication_sha256 tenant_publication_sha256 policy_id policy_revision policy_sha256 window_id allocation_fence recovery_generation parent child ancestry_sha256 deadline ceiling",
    "receipt": "format deployment_id operation_id action request_sha256 authority_sha256 revision fence state subject_sha256 head_sha256 recorded_at",
}
ACK_FIELDS = [
    "enrollment_id",
    "authority_sha256",
    "command_sha256",
    "receipt_sha256",
    "head_sha256",
    "fence",
    "tail_sequence",
    "tail_sha256",
    "source_sha256",
    "inventory_sha256",
    "database_origin_sha256",
    "schema_origin_sha256",
    "binding_sha256",
]
ORIGIN_FIELDS = [
    "installation_operation_id",
    "original_authority_sha256",
    "database_origin_sha256",
    "schema_origin_sha256",
    "binding_sha256",
]


def operation(value):
    _require(
        type(value) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", value) is not None
    )
    return value


def domain_id(value):
    _text(value)
    _require(len(value) <= 128)
    return value


def positive(value, maximum=2**53 - 1):
    return _nat(value, maximum, 1)


def vec4(value):
    _closed(value, ("tokens", "tool_calls", "model_calls", "cost_microunits"))
    for amount in value.values():
        _nat(amount)
    return value


def original_deadline(value):
    _require(type(value) is str and DEADLINE.fullmatch(value) is not None)
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        _require(False)
    return value


def installation_id(value):
    _require(
        type(value) is str
        and re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", value) is not None
    )
    _require(str(uuid.UUID(value)) == value)
    return value


def _decode(raw, kind):
    _require(type(raw) is bytes and 0 < len(raw) <= LIMITS[kind])
    try:
        value = strict_json(raw, max_bytes=LIMITS[kind])
        _require(canonical_json(value) == raw)
        return value
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise BudgetAllocationError("budget_allocation_input") from None


def purpose(raw):
    value = _decode(raw, "purpose")
    _closed(value, observation._FIELDS)
    _require(all(value[name] == expected for name, expected in PURPOSE_LITERALS.items()))
    # Validate the actual publisher carrier. Substituting observation literals
    # would both misattribute this original and change its byte-limit boundary.
    operation(value["operation_id"])
    installation_id(value["installation_operation_id"])
    for name in observation._FIELDS:
        if name.endswith("_sha256"):
            _sha(value[name])
    for item in _closed(
        value["identity"], ("deployment_id", "environment_id", "recovery_generation")
    ).values():
        _text(item)
    for name in ("authority_id", "window_id"):
        _text(value[name])
    _require(_utc6(value["window_start"]) < _utc6(value["window_end"]), "budget_allocation_window")
    sources = value["review_sources"]
    _require(type(sources) is list and 1 <= len(sources) <= 256)
    previous = None
    for source in sources:
        _closed(source, ("source_environment_id", "repository_binding_id", "review_policy_digest"))
        key = canonical_json(
            [
                _text(source["source_environment_id"]),
                _text(source["repository_binding_id"], nul=True),
                _sha(source["review_policy_digest"]),
            ]
        )
        _require(previous is None or previous < key)
        previous = key
    return value


def accounting(value):
    _closed(value, ("assembly_intent_sha256", "assembly_receipt_sha256", "domains"))
    _sha(value["assembly_intent_sha256"])
    _sha(value["assembly_receipt_sha256"])
    for row in _closed(value["domains"], DOMAINS).values():
        _closed(row, ACK_FIELDS)
        _text(row["enrollment_id"])
        positive(row["fence"])
        _nat(row["tail_sequence"])
        for key in ACK_FIELDS:
            if key.endswith("_sha256"):
                _sha(row[key])
    return value


def publication_id(deployment, revision, request_sha):
    return "allocation-publication:" + digest(canonical_json([deployment, revision, request_sha]))


def bind_operation_id(deployment, verification):
    return "allocation-bind:" + digest(canonical_json([deployment, verification]))


def ancestry(value):
    return digest(
        canonical_json(
            {
                name: value[name]
                for name in (
                    "deployment_id",
                    "tenant_id",
                    "application_project_id",
                    "parent",
                    "child",
                )
            }
        )
    )


def _common(value, kind):
    for name, item in value.items():
        if name.endswith("_sha256"):
            nullable = (kind, name) in (
                ("head", "publication_sha256"),
                ("publication", "previous_publication_sha256"),
            )
            if item is not None or not nullable:
                _sha(item)
    if "deployment_id" in value:
        _text(value["deployment_id"])
    if "accounting" in value:
        accounting(value["accounting"])
        _require(value["source_accounting_sha256"] == digest(canonical_json(value["accounting"])))


def command(raw):
    value = _record(raw, "command")
    _require(value["action"] in ACTIONS)
    operation(value["operation_id"])
    _nat(value["expected_revision"])
    _nat(value["expected_fence"])
    action, subject = value["action"], value["subject"]
    if action in ("register", "revoke"):
        _require(subject is None)
        if action == "register":
            _require(value["expected_revision"] == value["expected_fence"] == 0)
    elif action == "publish":
        _closed(
            subject,
            [
                "tenant_id",
                "policy_id",
                "policy_revision",
                "policy_sha256",
                "source_environment_id",
                "import_generation",
                "import_sha256",
            ],
        )
        for name in ("tenant_id", "policy_id", "source_environment_id"):
            _text(subject[name])
        _require(_nat(subject["policy_revision"]) == 1)
        positive(subject["import_generation"])
        _sha(subject["policy_sha256"])
        _sha(subject["import_sha256"])
    else:
        _closed(subject, ("verification_id",))
        domain_id(subject["verification_id"])
    return value


def _record(raw, kind):
    value = _closed(_decode(raw, kind), FIELDS[kind].split())
    _require(value["format"] == "aep.budget-allocation-" + kind + ".v1")
    _common(value, kind)
    return value


def registration(raw):
    value = _record(raw, "registration")
    operation(value["registration_operation_id"])
    _utc6(value["registered_at"])
    return value


def head(raw):
    value = _record(raw, "head")
    _nat(value["revision"], 257)
    _nat(value["publication_revision"], 256)
    positive(value["fence"], 2)
    _require((value["publication_revision"] == 0) == (value["publication_sha256"] is None))
    if value["state"] == "open":
        _require(
            value["fence"] == 1
            and value["terminal_operation_id"] is None
            and value["revision"] == value["publication_revision"]
        )
    else:
        _require(
            value["state"] == "revoked"
            and value["fence"] == 2
            and value["revision"] == value["publication_revision"] + 1
        )
        operation(value["terminal_operation_id"])
    return value


def publication(raw):
    value = _record(raw, "publication")
    positive(value["revision"], 256)
    operation(value["operation_id"])
    operation(value["publication_id"])
    _require(
        value["publication_id"]
        == publication_id(value["deployment_id"], value["revision"], value["request_sha256"])
    )
    _require((value["revision"] == 1) == (value["previous_publication_sha256"] is None))
    origin = _closed(value["origin"], ORIGIN_FIELDS)
    installation_id(origin["installation_operation_id"])
    for name in ORIGIN_FIELDS[1:]:
        _sha(origin[name])
    for name in ("tenant_id", "policy_id", "window_id", "recovery_generation"):
        _text(value[name])
    _require(value["domain"] == "application_db")
    _require(_nat(value["policy_revision"]) == _nat(value["allocation_fence"]) == 1)
    _require(_utc6(value["window_start"]) < _utc6(value["window_end"]))
    _utc6(value["published_at"])
    vec4(value["allocated_vector"])
    imported = _closed(
        value["review_import"], ("environment_id", "generation", "record_sha256", "review_source")
    )
    _text(imported["environment_id"])
    positive(imported["generation"])
    _sha(imported["record_sha256"])
    source = _closed(
        imported["review_source"],
        ("source_environment_id", "repository_binding_id", "review_policy_digest"),
    )
    _text(source["source_environment_id"])
    _text(source["repository_binding_id"], nul=True)
    _sha(source["review_policy_digest"])
    _require(imported["environment_id"] == source["source_environment_id"])
    return value


def verification(raw):
    value = _record(raw, "verification")
    for name in (
        "environment_id",
        "tenant_id",
        "application_project_id",
        "policy_id",
        "window_id",
        "recovery_generation",
    ):
        _text(value[name])
    for name in ("operation_id", "verification_id", "c10_reservation_id", "application_project_id"):
        domain_id(value[name])
    operation(value["allocation_operation_id"])
    _require(
        value["allocation_operation_id"]
        == bind_operation_id(value["deployment_id"], value["verification_id"])
    )
    positive(value["publication_revision"], 256)
    _require(_nat(value["policy_revision"]) == _nat(value["allocation_fence"]) == 1)
    for key, kind, owner in (
        ("parent", "c10_operation", "operation_id"),
        ("child", "c10_verification", "verification_id"),
    ):
        row = _closed(value[key], ("envelope_id", "revision", "owner_kind", "owner_id"))
        domain_id(row["envelope_id"])
        positive(row["revision"])
        _require(row["owner_kind"] == kind and row["owner_id"] == value[owner])
        domain_id(row["owner_id"])
    _require(value["parent"]["envelope_id"] != value["child"]["envelope_id"])
    _require(value["ancestry_sha256"] == ancestry(value))
    original_deadline(value["deadline"])
    vec4(value["ceiling"])
    return value


def receipt(raw):
    value = _record(raw, "receipt")
    operation(value["operation_id"])
    _require(value["action"] in ACTIONS)
    _nat(value["revision"], 257)
    positive(value["fence"], 2)
    _require((value["state"], value["fence"]) in (("open", 1), ("revoked", 2)))
    _require((value["action"] == "revoke") == (value["state"] == "revoked"))
    _utc6(value["recorded_at"])
    return value


PARSERS = dict(
    purpose=purpose,
    command=command,
    registration=registration,
    head=head,
    publication=publication,
    verification=verification,
    receipt=receipt,
)


@dataclass(frozen=True, slots=True, repr=False)
class AllocationRecord:
    kind: str
    canonical_bytes: bytes

    def __post_init__(self):
        _require(type(self.kind) is str and self.kind in PARSERS)
        PARSERS[self.kind](self.canonical_bytes)

    @property
    def record(self):
        return PARSERS[self.kind](self.canonical_bytes)

    @property
    def sha256(self):
        return digest(self.canonical_bytes)
