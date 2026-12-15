"""Protected joint originals; candidate bytes are never custodian approval."""

from dataclasses import dataclass
from weakref import WeakKeyDictionary

from ai_support.contracts import canonical_json, strict_json
from ai_support.domain_budgets.enrollment_records import DOMAINS, digest, encode, require

from . import allocation_current_custody_records as records
from .allocation_enrollment import _Assembly
from .budget_allocation_authority import _join as join_original
from .budget_allocation_authority import _purpose as observation_purpose
from .budget_allocation_publisher_authority import _load as load_publisher
from .configuration_database import _require_asa_owner
from .installation_database_io import validate_payload
from .installation_intent_state import protected

FILE = "allocation-current-custody-authority.json"
_JOINTS = WeakKeyDictionary()


def _originals(owner, domains):
    _require_asa_owner(owner)
    require(type(domains) is dict and tuple(domains) == DOMAINS)
    assembly = _Assembly(domains)
    publisher = load_publisher(owner)
    _join_originals(owner, domains, publisher, assembly)
    return assembly, publisher


def _join_originals(owner, domains, publisher, assembly):
    require(publisher._owner is owner)
    require(tuple(assembly.owners.items()) == tuple(domains.items()))
    publisher._local()
    assembly._gate()
    purpose = publisher.value
    observation = observation_purpose(assembly.purpose_raw)
    require(
        all(
            purpose[key] == observation[key]
            for key in (
                "installation_operation_id",
                "original_authority_sha256",
                "database_origin_sha256",
                "schema_origin_sha256",
                "binding_sha256",
                "identity",
                "global_policy_sha256",
                "window_id",
                "window_start",
                "window_end",
            )
        ),
        "allocation_current_original_mismatch",
    )
    payload = validate_payload(strict_json(owner._lineage.payload_raw))
    for value in (purpose, observation):
        join_original(value, payload, owner._lineage.originals.journal.installation)
    app = domains["application_db"]
    require(owner._lineage.payload_raw == app._lineage.payload_raw)
    require(owner._lineage.locator_raw == app._lineage.locator_raw)
    require(
        owner._lineage.originals.journal.installation.raw
        == app._lineage.originals.journal.installation.raw
    )
    require(canonical_json(payload["pin_record"]["pin"]) == owner._lineage.originals.journal.pin)
    require(canonical_json(payload["pin_record"]["installation"]) == owner._lineage.locator_raw)
    return purpose


def _candidate(owner, domains, *, reservation_operation_id):
    """Detached proposal from genuine originals; never writes or approves a leaf."""
    assembly, publisher = _originals(owner, domains)
    return _retained_candidate(owner, domains, publisher, assembly, reservation_operation_id)


def _retained_candidate(owner, domains, publisher, assembly, reservation_operation_id):
    purpose = _join_originals(owner, domains, publisher, assembly)
    result = {
        "format": "aep.installation-allocation-current-custody.v1",
        "purpose": "allocation-current-custody-v1",
        "reservation_operation_id": reservation_operation_id,
        **{key: purpose[key] for key in records.COMMON},
        "publisher_authority_sha256": digest(publisher.raw),
        "assembly": {
            "authority_sha256": digest(assembly.raw),
            "intent_sha256": assembly.intent_digest,
            **{
                key: assembly.authority[key]
                for key in (
                    "journal_binding_sha256",
                    "installation_locator_sha256",
                    "journal_pin_sha256",
                )
            },
            "genesis_object_reference": assembly.authority["genesis_head"],
        },
        "domains": {},
    }
    for domain in DOMAINS:
        original = assembly.domain_authorities[domain].record
        selected = original.record
        result["domains"][domain] = {
            key: original.digest
            if key == "enrollment_authority_sha256"
            else digest(encode(assembly.intent["domains"][domain]["command"]))
            if key == "enrollment_command_sha256"
            else selected[key]
            for key in records.DOMAIN_FIELDS
        }
    raw = encode(result, records.LIMIT)
    records.authority(raw)
    require(
        reservation_operation_id
        not in {
            purpose["operation_id"],
            assembly.intent["assembly_id"],
            *(v["installation_operation_id"] for v in result["domains"].values()),
            *(assembly.intent["domains"][d]["command"]["operation_id"] for d in DOMAINS),
        }
    )
    return raw


@dataclass(frozen=True, eq=False, repr=False)
class _JointOriginal:
    owner: object
    domains: dict
    raw: bytes
    root_identity: tuple
    file_identity: tuple
    publisher: object
    assembly: object

    def _local(self):
        require(self in _JOINTS, "allocation_current_original_unavailable")
        require(
            _JOINTS[self]
            == (
                self.owner,
                tuple(self.domains.items()),
                self.raw,
                self.root_identity,
                self.file_identity,
                self.publisher,
                self.assembly,
            ),
            "allocation_current_original_unavailable",
        )
        self.owner._local()
        for owner in self.domains.values():
            owner._local()
        root = self.owner._lineage.originals.root
        require(self.owner._identity(root, directory=True) == self.root_identity)
        require(self.owner._identity(root / FILE) == self.file_identity)
        require(protected(root / FILE, records.LIMIT) == self.raw)
        value = records.authority(self.raw)
        require(
            _retained_candidate(
                self.owner,
                self.domains,
                self.publisher,
                self.assembly,
                value["reservation_operation_id"],
            )
            == self.raw,
            "allocation_current_original_mismatch",
        )
        require(self.owner._identity(root, directory=True) == self.root_identity)
        require(self.owner._identity(root / FILE) == self.file_identity)

    def recheck(self):
        self._local()
        _require_asa_owner(self.owner)
        self.publisher.recheck()
        self._local()

    def __reduce_ex__(self, protocol):
        raise TypeError("Joint custody cannot be serialized")


def _load(owner, domains):
    _require_asa_owner(owner)
    assembly, publisher = _originals(owner, domains)
    root = owner._lineage.originals.root
    root_identity = owner._identity(root, directory=True)
    file_identity = owner._identity(root / FILE)
    raw = protected(root / FILE, records.LIMIT)
    records.authority(raw)
    result = _JointOriginal(
        owner, dict(domains), raw, root_identity, file_identity, publisher, assembly
    )
    _JOINTS[result] = (
        owner,
        tuple(result.domains.items()),
        raw,
        root_identity,
        file_identity,
        publisher,
        assembly,
    )
    result.recheck()
    return result
