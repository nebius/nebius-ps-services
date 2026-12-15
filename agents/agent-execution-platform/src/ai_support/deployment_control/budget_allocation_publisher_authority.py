"""Retained publisher original; parsing and candidate bytes grant no authority."""

import os
from dataclasses import dataclass
from weakref import WeakKeyDictionary

from ai_support.contracts import strict_json

from .budget_allocation_authority import BudgetAllocationError, _join, _require
from .budget_allocation_records import LIMITS, PURPOSE_FILE, purpose
from .configuration_database import _ASA_OWNERS, _require_asa_owner
from .installation_database_io import validate_payload
from .installation_intent_state import protected

_PUBLISHERS = WeakKeyDictionary()


def _identities(owner):
    root = owner._lineage.originals.root
    try:
        return (root, owner._identity(root, directory=True), owner._identity(root / PURPOSE_FILE))
    except OSError:
        raise BudgetAllocationError("budget_allocation_owner_unavailable") from None


@dataclass(frozen=True, eq=False, repr=False)
class _PublisherAuthority:
    _owner: object
    _proof: object
    _lineage: object
    _connection: object
    raw: bytes
    _payload: bytes
    _original: bytes
    _root: object
    _root_identity: tuple
    _file_identity: tuple

    @property
    def value(self):
        return purpose(self.raw)

    def _binding(self):
        return (
            id(self._owner),
            id(self._proof),
            id(self._lineage),
            id(self._connection),
            self.raw,
            self._payload,
            self._original,
            self._root,
            self._root_identity,
            self._file_identity,
        )

    def _local(self):
        """Retained custody only; the fixed caller still admits its SQL worker."""
        _require(self in _PUBLISHERS, "budget_allocation_owner_unavailable")
        _require(_PUBLISHERS[self] == self._binding(), "budget_allocation_owner_unavailable")
        owner = self._owner
        _require(
            _ASA_OWNERS.get(owner) is self._proof
            and self._proof.pid == os.getpid()
            and owner._lineage is self._lineage
            and self._proof.lineage is self._lineage
            and owner._connection is self._connection,
            "budget_allocation_owner_unavailable",
        )
        owner._local()
        root = owner._lineage.originals.root
        _require(root == self._root, "budget_allocation_owner_unavailable")
        _require(
            _identities(owner) == (self._root, self._root_identity, self._file_identity)
            and protected(root / PURPOSE_FILE, LIMITS["purpose"]) == self.raw
            and owner._lineage.payload_raw == self._payload
            and owner._lineage.originals.journal.installation.raw == self._original,
            "budget_allocation_owner_unavailable",
        )
        _join(
            self.value,
            validate_payload(strict_json(self._payload)),
            owner._lineage.originals.journal.installation,
        )
        owner._local()
        _require(
            _identities(owner) == (self._root, self._root_identity, self._file_identity),
            "budget_allocation_owner_unavailable",
        )

    def recheck(self):
        self._local()
        _require(
            _require_asa_owner(self._owner) is self._proof, "budget_allocation_owner_unavailable"
        )
        self._local()

    def __reduce_ex__(self, protocol):
        raise TypeError("Publisher purpose custody cannot be serialized")


def _load(owner):
    """The original owner selects its fixed protected child on its owner loop."""
    proof = _require_asa_owner(owner)
    lineage = owner._lineage
    root, root_identity, file_identity = _identities(owner)
    raw = protected(root / PURPOSE_FILE, LIMITS["purpose"])
    value = purpose(raw)
    _join(
        value,
        validate_payload(strict_json(lineage.payload_raw)),
        lineage.originals.journal.installation,
    )
    result = _PublisherAuthority(
        owner,
        proof,
        lineage,
        owner._connection,
        raw,
        lineage.payload_raw,
        lineage.originals.journal.installation.raw,
        root,
        root_identity,
        file_identity,
    )
    _PUBLISHERS[result] = result._binding()
    result.recheck()
    return result
