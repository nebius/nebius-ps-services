"""Retain the external Funding original under the authenticated publisher root."""

from dataclasses import dataclass
from weakref import WeakKeyDictionary

from ai_support.contracts import strict_json

from .allocation_enrollment import _require_allocation_preparation
from .application_funding_records import FUNDING_PURPOSE_FILE, funding_purpose
from .budget_allocation_authority import _join, _require
from .installation_database_io import validate_payload
from .installation_intent_state import protected

_ORIGINALS = WeakKeyDictionary()
_SHARED = (
    "installation_operation_id",
    "identity",
    "original_authority_sha256",
    "database_origin_sha256",
    "schema_origin_sha256",
    "binding_sha256",
    "global_policy_sha256",
    "window_id",
    "window_start",
    "window_end",
)


def _read(state):
    owner = state.owner
    state.check()
    root = owner._lineage.originals.root
    path = root / FUNDING_PURPOSE_FILE
    root_id = owner._identity(root, directory=True)
    file_id = owner._identity(path)
    raw = protected(path, 1024**2)
    value = funding_purpose(raw)
    _join(
        value,
        validate_payload(strict_json(owner._lineage.payload_raw)),
        owner._lineage.originals.journal.installation,
    )
    publisher = state.joint.publisher.value
    _require(all(value[k] == publisher[k] for k in _SHARED), "budget_allocation_scope")
    _require(owner._identity(root, directory=True) == root_id and owner._identity(path) == file_id)
    state.check()
    return root, root_id, file_id, raw


@dataclass(frozen=True, eq=False, repr=False)
class _FundingOriginal:
    raw: bytes

    def __reduce_ex__(self, protocol):
        raise TypeError("Funding originals cannot be serialized")


def _check(original, state):
    _require(
        type(original) is _FundingOriginal and original in _ORIGINALS,
        "budget_allocation_original_unavailable",
    )
    prior, binding = _ORIGINALS[original]
    _require(
        prior is state and original.raw == binding[-1] and _read(state) == binding,
        "budget_allocation_original_unavailable",
    )


def _load(owner):
    state = _require_allocation_preparation(owner)
    binding = _read(state)
    original = _FundingOriginal(binding[-1])
    _ORIGINALS[original] = (state, binding)
    _check(original, state)
    return original
