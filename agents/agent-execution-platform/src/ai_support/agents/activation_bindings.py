"""Private current candidate facts; no active AgentVersion or model authority.

The invocation owner authenticates and locks all earlier resources before this
adapter reads settings. Canonical snapshots are inert after their transaction;
consumers must recheck through the retained owner before using current facts.
"""

from dataclasses import dataclass

from ai_support._protected_key import check_cancelled
from ai_support.agents.duty_policy import load_duty_policy
from ai_support.agents.invocation_records import InvocationError, require, sha, timestamp
from ai_support.agents.invocations import CurrentAgentInvocationAuthority, read_current_invocation
from ai_support.agents.service import validate_draft
from ai_support.agents.specialist_contracts import SpecialistContracts
from ai_support.contracts import ContractRegistry, canonical_json, strict_json

_ISSUER = object()
_ROLES = ("root", "reviewer", "verifier")


@dataclass(frozen=True, slots=True, repr=False, init=False)
class _CandidateSlot:
    role: str
    parent_agent_definition_id: str | None
    purpose: str
    _reference_bytes: bytes
    canonical_settings: bytes

    def __init__(self, issuer, role, parent, purpose, reference_bytes, settings_bytes):
        require(issuer is _ISSUER)
        for key, value in (
            ("role", role),
            ("parent_agent_definition_id", parent),
            ("purpose", purpose),
            ("_reference_bytes", reference_bytes),
            ("canonical_settings", settings_bytes),
        ):
            object.__setattr__(self, key, value)

    def __reduce__(self):
        raise TypeError("Current candidate facts are not serializable")

    @property
    def reference(self):
        return strict_json(self._reference_bytes)

    @property
    def settings(self):
        return strict_json(self.canonical_settings)

    @property
    def model_selection(self):
        return self.settings["model_selection"]

    @property
    def definition(self):
        # The pure purpose mapper needs only these authored settings. This is
        # deliberately not an active AgentDefinition or TrustedBindingSlot.
        return {"settings": self.settings}


@dataclass(frozen=True, slots=True, repr=False, init=False)
class CurrentActivationBindingContext:
    _authority: CurrentAgentInvocationAuthority
    _original_bytes: bytes
    slots: tuple[_CandidateSlot, ...]

    def __init__(self, issuer, authority, original_bytes, slots):
        require(issuer is _ISSUER and type(authority) is CurrentAgentInvocationAuthority)
        object.__setattr__(self, "_authority", authority)
        object.__setattr__(self, "_original_bytes", original_bytes)
        object.__setattr__(self, "slots", slots)

    def __reduce__(self):
        raise TypeError("Current activation binding context is not serializable")

    @property
    def tenant_id(self):
        return strict_json(self._original_bytes)["tenant_id"]

    @property
    def application_project_id(self):
        return strict_json(self._original_bytes)["application_project_id"]

    @property
    def invocation_id(self):
        return strict_json(self._original_bytes)["invocation_id"]

    @property
    def expires_at(self):
        return strict_json(self._original_bytes)["expires_at"]

    @property
    def original_sha256(self):
        return sha(self._original_bytes)

    def recheck(self):
        """Reload with the same genuine authority, never a caller replacement."""
        current = read_activation_binding_context(self._authority, self.invocation_id)
        require(current._original_bytes == self._original_bytes and current.slots == self.slots)
        check_cancelled(self._authority._duty.cancel_event)
        return self


def _settings_slot(role, parent, reference, settings, registry, catalog, purposes):
    """Pure validation only; this helper cannot issue a current context."""
    try:
        registry.validate("AgentSettings", settings)
        validate_draft(settings, catalog)
        require(not settings["helpers"] and settings["scorer_selection"] is None)
        raw = canonical_json(settings)
        require(sha(raw) == reference["candidate_digest"])
        facts = _CandidateSlot(_ISSUER, role, parent, "", canonical_json(reference), raw)
        purpose = catalog._purpose(facts)
        if role != "root":
            require(purpose == purposes[role])
        return _CandidateSlot(_ISSUER, role, parent, purpose, facts._reference_bytes, raw)
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError):
        raise InvocationError("Agent invocation unavailable") from None


def read_activation_binding_context(
    authority: CurrentAgentInvocationAuthority, invocation_id: str
) -> CurrentActivationBindingContext:
    """Read exactly three current authored candidates under invocation custody.

    No caller-supplied settings, callbacks, defaults or eligibility projections
    participate. The original reader owns all ordered locks and current checks.
    """
    require(type(authority) is CurrentAgentInvocationAuthority)
    original = read_current_invocation(authority, invocation_id)
    record = original.record
    registry, catalog = ContractRegistry(), SpecialistContracts()
    policy = strict_json(load_duty_policy().canonical)
    purposes = {duty["role"]: duty["purpose"] for duty in policy["duties"]}
    slots = []
    for role in _ROLES:
        reference = record[role]
        row = authority.db.execute(
            "SELECT tenant_id,application_project_id,agent_definition_id,revision,"
            "candidate_digest,created_by,settings FROM aep.agent_definitions "
            "WHERE tenant_id=%s AND application_project_id=%s "
            "AND agent_definition_id=%s AND revision=%s",
            (
                authority.tenant,
                authority.project,
                reference["agent_definition_id"],
                reference["revision"],
            ),
        ).fetchone()
        require(
            row is not None
            and tuple(row[:6])
            == (
                record["tenant_id"],
                record["application_project_id"],
                reference["agent_definition_id"],
                reference["revision"],
                reference["candidate_digest"],
                reference["author_principal_id"],
            )
        )
        slots.append(
            _settings_slot(
                role,
                None if role == "root" else record["root"]["agent_definition_id"],
                reference,
                row[6],
                registry,
                catalog,
                purposes,
            )
        )
    result = CurrentActivationBindingContext(
        _ISSUER, authority, original.canonical_bytes, tuple(slots)
    )
    # Include work after the original reader in the same expiry/cancellation
    # boundary. Construct the result before the final current-authority check.
    require(authority.manage() < timestamp(record["expires_at"]))
    check_cancelled(authority._duty.cancel_event)
    return result
