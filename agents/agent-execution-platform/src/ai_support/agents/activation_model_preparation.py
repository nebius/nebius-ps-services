"""Nonspending choices from actual invocation custody and consulted M63 originals.

Selection shape and provenance confer no configuration eligibility, model grant,
resolved binding, successful activation or authority to make a model call.
"""

from dataclasses import dataclass

from ai_support._protected_key import check_cancelled
from ai_support.agents.activation_bindings import (
    CurrentActivationBindingContext,
    _CandidateSlot,
    read_activation_binding_context,
)
from ai_support.agents.activation_defaults_reader import (
    _current,
    _DefaultsGuard,
    _DefaultsSnapshot,
    _lock_defaults,
    _selection,
)
from ai_support.agents.invocation_records import require, sha, timestamp
from ai_support.agents.invocations import CurrentAgentInvocationAuthority, _assignment, _stored
from ai_support.contracts import canonical_json, strict_json

_ISSUER = object()
_ROLES = ("root", "reviewer", "verifier")


@dataclass(frozen=True, slots=True, repr=False, init=False)
class _PreparedChoice:
    candidate: _CandidateSlot
    source: str
    _selection_bytes: bytes
    _provenance_bytes: bytes

    def __init__(self, issuer, candidate, source, selection, provenance):
        require(issuer is _ISSUER)
        for name, value in (
            ("candidate", candidate),
            ("source", source),
            ("_selection_bytes", selection),
            ("_provenance_bytes", canonical_json(provenance)),
        ):
            object.__setattr__(self, name, value)

    def __reduce__(self):
        raise TypeError("Current model choices are not serializable")

    @property
    def selection(self):
        return strict_json(self._selection_bytes)

    @property
    def default_provenance(self):
        return strict_json(self._provenance_bytes)

    @property
    def parent_agent_definition_id(self):
        return self.candidate.parent_agent_definition_id


@dataclass(frozen=True, slots=True, repr=False, init=False)
class CurrentActivationModelPreparation:
    binding: CurrentActivationBindingContext
    choices: tuple[_PreparedChoice, ...]
    _guard: _DefaultsGuard | None
    _defaults: _DefaultsSnapshot | None
    _purposes: tuple[str, ...]

    def __init__(self, issuer, binding, choices, guard, defaults, purposes):
        require(issuer is _ISSUER and type(binding) is CurrentActivationBindingContext)
        for name, value in (
            ("binding", binding),
            ("choices", choices),
            ("_guard", guard),
            ("_defaults", defaults),
            ("_purposes", purposes),
        ):
            object.__setattr__(self, name, value)

    def __reduce__(self):
        raise TypeError("Current model preparation is not serializable")

    def recheck(self):
        authority = self.binding._authority
        _current(authority)
        if self._guard is not None:
            self._guard.check_held()
        self.binding.recheck()
        if self._guard is not None:
            require(self._guard.read(self._purposes) == self._defaults)
        require(_current(authority) < timestamp(self.binding.expires_at))
        check_cancelled(authority._duty.cancel_event)
        return self


def _discover(authority, invocation_id):
    """Reuse actual original and assignment owners without taking invocation head."""
    _current(authority)
    original = _stored(authority, invocation_id)
    record = original.record
    assignment, assignment_record = _assignment(authority, record["canonical_target"])
    receipt = strict_json(assignment.original_bytes)
    require(sha(canonical_json(assignment_record)) == record["assignment_original_sha256"])
    require(assignment_record["policy_original_sha256"] == record["policy_original_sha256"])
    settings = []
    for role in _ROLES:
        reference = record[role]
        require(receipt[role] == reference)
        row = authority.db.execute(
            "SELECT settings FROM aep.agent_definitions WHERE tenant_id=%s "
            "AND application_project_id=%s AND agent_definition_id=%s AND revision=%s",
            (
                authority.tenant,
                authority.project,
                reference["agent_definition_id"],
                reference["revision"],
            ),
        ).fetchone()
        require(row is not None)
        configured = row[0]["model_selection"]
        if configured is not None:
            _selection(authority._duty.domain.registry, configured)
        settings.append(canonical_json(row[0]))
    _current(authority)
    return original.canonical_bytes, tuple(settings)


def prepare_activation_model_choices(
    authority: CurrentAgentInvocationAuthority, invocation_id: str
) -> CurrentActivationModelPreparation:
    """Fresh entry only; subsequent use must recheck the returned preparation."""
    # Freshness itself can lock authority rows. Reject binding-first entry
    # before it, using only this actual backend's non-authorizing lock state.
    require(type(authority) is CurrentAgentInvocationAuthority)
    locked = authority.db.execute(
        "SELECT EXISTS(SELECT 1 FROM pg_catalog.pg_locks "
        "WHERE locktype='relation' AND pid=pg_backend_pid() AND granted "
        "AND database=(SELECT oid FROM pg_catalog.pg_database WHERE datname=current_database()) "
        "AND relation='aep.agent_invocation_heads'::regclass "
        "AND mode IN ('RowShareLock','RowExclusiveLock','ShareUpdateExclusiveLock',"
        "'ShareLock','ShareRowExclusiveLock','ExclusiveLock','AccessExclusiveLock'))"
    ).fetchone()
    require(locked == (False,))
    _current(authority)
    original, discovered = _discover(authority, invocation_id)
    consult = any(strict_json(raw)["model_selection"] is None for raw in discovered)
    guard = _lock_defaults(authority) if consult else None
    binding = read_activation_binding_context(authority, invocation_id)
    require(binding._original_bytes == original)
    require(tuple(slot.canonical_settings for slot in binding.slots) == discovered)
    purposes = tuple(
        dict.fromkeys(slot.purpose for slot in binding.slots if slot.model_selection is None)
    )
    defaults = guard.read(purposes) if guard is not None else None
    registry = authority._duty.domain.registry
    choices = []
    for slot in binding.slots:
        selection, source = slot.model_selection, "configured"
        provenance = {
            "state": "unconsulted",
            "purpose": slot.purpose,
            "revision": None,
            "record_sha256": None,
            "member": None,
        }
        if selection is None:
            require(defaults is not None)
            provenance = defaults.provenance(slot.purpose)
            member = provenance["member"]
            selection = None if member is None else member["selection"]
            source = "purpose_default"
            if selection is None:
                require(slot.parent_agent_definition_id is not None and choices)
                parent = choices[0]
                require(
                    parent.candidate.reference["agent_definition_id"]
                    == slot.parent_agent_definition_id
                )
                selection, source = parent.selection, "parent"
        raw = _selection(registry, selection)
        choices.append(_PreparedChoice(_ISSUER, slot, source, raw, provenance))
    result = CurrentActivationModelPreparation(
        _ISSUER, binding, tuple(choices), guard, defaults, purposes
    )
    require(_current(authority) < timestamp(binding.expires_at))
    check_cancelled(authority._duty.cancel_event)
    return result
