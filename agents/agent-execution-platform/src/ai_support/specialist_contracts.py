"""Pure specialist contracts and binding choices over trusted owner snapshots.

A choice is not a grant, provider qualification, stored binding or dispatch.
Only the release-packaged catalog and existing contract registry are read.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any

from ai_support.contracts import ContractRegistry, canonical_json, strict_json

_PURPOSES = frozenset(
    {
        "general",
        "code",
        "investigation",
        "decision",
        "troubleshooting",
        "judging",
        "review",
        "verification",
    }
)
_ROLES = frozenset({"root", "helper", "reviewer", "verifier"})
_ALIASES = {
    "decision-advisor": ("DecisionTaskInput", "DecisionTaskResult"),
    "troubleshooter": ("TroubleshootingTaskInput", "TroubleshootingTaskResult"),
    "judge": ("JudgeTaskInput", "JudgeTaskResult"),
}
_TEMPLATE_OUTPUTS = {
    "managed-agent": "task-result",
    "support-agent": "diagnostic-task-result",
    "decision-advisor": "decision-task-result",
    "troubleshooter": "troubleshooting-task-result",
    "judge": "judge-task-result",
}
_ERRORS = frozenset(
    {
        "schema",
        "catalog",
        "identity",
        "scope",
        "inactive",
        "graph",
        "purpose",
        "override",
        "selection",
        "eligibility",
    }
)


class SpecialistContractError(ValueError):
    """A bounded rejection without caller values or chained validator details."""

    __slots__ = ("_code",)

    def __init__(self, code: str):
        if type(code) is not str or code not in _ERRORS:
            raise ValueError("Unknown specialist rejection category")
        super().__init__("Specialist contract rejected: " + code)
        self._code = code

    @property
    def code(self) -> str:
        return self._code


def _require(condition: bool, code: str) -> None:
    if not condition:
        raise SpecialistContractError(code)


def _preflight(value: Any) -> None:
    """Reject foreign values before serializers or schema validators inspect them."""
    kind = type(value)
    if kind is dict:
        _require(all(type(key) is str for key in value), "schema")
        for child in value.values():
            _preflight(child)
    elif kind is list:
        for child in value:
            _preflight(child)
    else:
        _require(
            value is None or kind is str or kind is int or kind is float or kind is bool,
            "schema",
        )


def _freeze(value: Any) -> Any:
    if type(value) is dict:
        _require(all(type(key) is str for key in value), "schema")
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if type(value) is list:
        return tuple(_freeze(item) for item in value)
    _require(
        value is None
        or type(value) is str
        or type(value) is int
        or type(value) is float
        or type(value) is bool,
        "schema",
    )
    return value


def _snapshot(value: Any) -> Any:
    try:
        _preflight(value)
        canonical_json(value)
        return _freeze(value)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise SpecialistContractError("schema") from None


def _plain(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_plain(item) for item in value]
    return value


def _identifier(value: Any) -> bool:
    return type(value) is str and 0 < len(value) <= 512


@dataclass(frozen=True, slots=True)
class TrustedBindingSlot:
    """Stored assignment projection; never constructed from request authority."""

    slot_id: str
    role: str
    parent_slot_id: str | None
    definition: Mapping[str, Any]
    attachment: Mapping[str, Any] | None
    override_allowed: bool

    def __post_init__(self) -> None:
        _require(_identifier(self.slot_id), "identity")
        _require(type(self.role) is str and self.role in _ROLES, "identity")
        _require(self.parent_slot_id is None or _identifier(self.parent_slot_id), "graph")
        _require(type(self.override_allowed) is bool, "override")
        _require(type(self.definition) is dict, "schema")
        _require(self.attachment is None or type(self.attachment) is dict, "schema")
        object.__setattr__(self, "definition", _snapshot(self.definition))
        object.__setattr__(self, "attachment", _snapshot(self.attachment))


@dataclass(frozen=True, slots=True)
class BindingContext:
    """Immutable supplied scope, reviewed slots, defaults and eligibility values."""

    tenant_id: str
    application_project_id: str
    cloud_workspace_id: str
    slots: tuple[TrustedBindingSlot, ...]
    purpose_defaults: Mapping[str, Any]
    eligible_selections: tuple[tuple[str, Mapping[str, Any]], ...]

    def __post_init__(self) -> None:
        _require(
            all(
                _identifier(value)
                for value in (self.tenant_id, self.application_project_id, self.cloud_workspace_id)
            ),
            "scope",
        )
        _require(type(self.slots) is list or type(self.slots) is tuple, "identity")
        _require(all(type(slot) is TrustedBindingSlot for slot in self.slots), "identity")
        _require(type(self.purpose_defaults) is dict, "schema")
        _require(
            type(self.eligible_selections) is list or type(self.eligible_selections) is tuple,
            "eligibility",
        )
        eligible = []
        for pair in self.eligible_selections:
            _require((type(pair) is tuple or type(pair) is list) and len(pair) == 2, "eligibility")
            purpose, selection = pair
            _require(type(purpose) is str and purpose in _PURPOSES, "purpose")
            _require(type(selection) is dict, "selection")
            eligible.append((purpose, _snapshot(selection)))
        object.__setattr__(self, "slots", tuple(self.slots))
        object.__setattr__(self, "purpose_defaults", _snapshot(self.purpose_defaults))
        object.__setattr__(self, "eligible_selections", tuple(eligible))


@dataclass(frozen=True, slots=True, init=False)
class BindingChoice:
    """Immutable choice record; each selection access returns an independent copy."""

    slot_id: str
    source: str
    _selection: Mapping[str, Any]

    def __init__(self, slot_id: str, source: str, selection: dict[str, Any]):
        object.__setattr__(self, "slot_id", slot_id)
        object.__setattr__(self, "source", source)
        object.__setattr__(self, "_selection", _snapshot(selection))

    @property
    def selection(self) -> dict[str, Any]:
        return _plain(self._selection)


class SpecialistContracts:
    """Validate specialist aliases and select complete values without effects."""

    def __init__(self) -> None:
        try:
            self._registry = ContractRegistry()
            catalog = strict_json(
                (Path(__file__).parent / "data/agent-templates.json").read_bytes()
            )
            templates = catalog["templates"]
            profiles = catalog["profiles"]
            _require(type(templates) is list and type(profiles) is list, "catalog")
            _require(len(templates) == len(_TEMPLATE_OUTPUTS), "catalog")
            _require(
                {row["template_id"]: row["output_contract_id"] for row in templates}
                == _TEMPLATE_OUTPUTS,
                "catalog",
            )
            self._profiles: dict[str, Mapping[str, Any]] = {}
            for profile in profiles:
                self._validate("AgentProfile", profile, "catalog")
                identity = profile["profile_id"]
                _require(identity not in self._profiles, "catalog")
                _require(
                    _TEMPLATE_OUTPUTS[profile["template_id"]] == profile["output_contract_id"],
                    "catalog",
                )
                self._profiles[identity] = _snapshot(profile)
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            raise SpecialistContractError("catalog") from None

    def _validate(self, name: str, value: Any, code: str = "schema") -> Any:
        try:
            _preflight(value)
            return self._registry.validate(name, value)
        except (ValueError, TypeError, RecursionError):
            raise SpecialistContractError(code) from None

    def profiles(self) -> tuple[dict[str, Any], ...]:
        """Return detached release profiles; listing confers no authority."""
        return tuple(_plain(self._profiles[key]) for key in sorted(self._profiles))

    def profile(self, reference: Any) -> dict[str, Any]:
        self._validate("AgentProfileReference", reference, "catalog")
        profile = self._profiles.get(reference["profile_id"])
        if profile is None:
            raise SpecialistContractError("catalog")
        _require(
            profile["revision"] == reference["revision"]
            and profile["digest"] == reference["digest"],
            "catalog",
        )
        return _plain(profile)

    def _alias(self, template_id: str, value: Any, result: bool) -> Any:
        _require(type(template_id) is str and template_id in _ALIASES, "schema")
        return self._validate(_ALIASES[template_id][int(result)], value)

    def validate_input(self, template_id: str, value: Any) -> Any:
        return self._alias(template_id, value, False)

    def validate_result(self, template_id: str, value: Any) -> Any:
        return self._alias(template_id, value, True)

    def _purpose(self, slot: TrustedBindingSlot) -> str:
        settings = slot.definition["settings"]
        template = settings["template_id"]
        reference = settings["profile"]
        if reference is not None:
            profile = self.profile(_plain(reference))
            _require(
                profile["template_id"] == template
                and profile["output_contract_id"] == settings["output_contract_id"],
                "identity",
            )
        if slot.role in {"reviewer", "verifier"}:
            return "review" if slot.role == "reviewer" else "verification"
        if template == "managed-agent":
            if reference is None:
                return "general"
            return {"coding": "code", "research": "investigation"}.get(
                reference["profile_id"], "general"
            )
        return {
            "support-agent": "investigation",
            "decision-advisor": "decision",
            "troubleshooter": "troubleshooting",
            "judge": "judging",
        }[template]

    def _stored(self, slot: TrustedBindingSlot, context: BindingContext) -> str:
        definition = _plain(slot.definition)
        self._validate("AgentDefinition", definition)
        _require(
            definition["tenant_id"] == context.tenant_id
            and definition["application_project_id"] == context.application_project_id,
            "scope",
        )
        _require(
            definition["state"] == "active"
            and definition["active_revision"] == definition["revision"]
            and not definition["blocking_codes"],
            "inactive",
        )
        attachment = _plain(slot.attachment)
        _require(slot.role != "helper" or attachment is not None, "identity")
        if attachment is not None:
            self._validate("WorkspaceAgentAttachment", attachment)
            _require(
                attachment["tenant_id"] == context.tenant_id
                and attachment["application_project_id"] == context.application_project_id
                and attachment["cloud_workspace_id"] == context.cloud_workspace_id,
                "scope",
            )
            _require(
                attachment["agent_definition_id"] == definition["agent_definition_id"]
                and attachment["agent_revision"] == definition["revision"],
                "identity",
            )
            _require(attachment["state"] == "active", "inactive")
        return self._purpose(slot)

    @staticmethod
    def _order(slots: Mapping[str, TrustedBindingSlot]) -> list[str]:
        counts = Counter(slot.role for slot in slots.values())
        _require(all(counts[role] == 1 for role in ("root", "reviewer", "verifier")), "graph")
        for slot in slots.values():
            _require(
                (slot.role == "root" and slot.parent_slot_id is None)
                or (slot.role != "root" and slot.parent_slot_id in slots),
                "graph",
            )
        ordered: list[str] = []
        active: set[str] = set()
        complete: set[str] = set()

        def visit(identifier: str) -> None:
            _require(identifier not in active, "graph")
            if identifier in complete:
                return
            active.add(identifier)
            parent = slots[identifier].parent_slot_id
            if parent is not None:
                visit(parent)
            active.remove(identifier)
            complete.add(identifier)
            ordered.append(identifier)

        for identifier in slots:
            visit(identifier)
        return ordered

    @staticmethod
    def _helper_closure(slots: Mapping[str, TrustedBindingSlot]) -> None:
        for parent in slots.values():
            saved = parent.definition["settings"]["helpers"]
            selected = {
                child.slot_id: child
                for child in slots.values()
                if child.role == "helper" and child.parent_slot_id == parent.slot_id
            }
            _require(
                len(saved) == len(selected) and {row["slot_id"] for row in saved} == set(selected),
                "identity",
            )
            for row in saved:
                child = selected[row["slot_id"]]
                _require(
                    row["agent_definition_id"] == child.definition["agent_definition_id"]
                    and row["agent_revision"] == child.definition["revision"],
                    "identity",
                )

    def choose_bindings(
        self, requested: Sequence[dict[str, Any]], context: BindingContext
    ) -> tuple[BindingChoice, ...]:
        _require(type(context) is BindingContext, "identity")
        _require(
            (type(requested) is tuple or type(requested) is list) and 3 <= len(requested) <= 9,
            "graph",
        )
        slots = {slot.slot_id: slot for slot in context.slots}
        _require(len(slots) == len(context.slots), "identity")
        rows: dict[str, dict[str, Any]] = {}
        for row in requested:
            self._validate("RequestedModelBinding", row)
            identifier = row["slot_id"]
            _require(identifier not in rows, "graph")
            _require(identifier in slots, "identity")
            slot = slots[identifier]
            _require(
                row["role"] == slot.role
                and row["parent_slot_id"] == slot.parent_slot_id
                and row["agent_definition_id"] == slot.definition.get("agent_definition_id")
                and row["agent_revision"] == slot.definition.get("revision"),
                "identity",
            )
            rows[identifier] = row
        _require(set(rows) == set(slots), "identity")
        order = self._order(slots)
        purposes = {identifier: self._stored(slot, context) for identifier, slot in slots.items()}
        for identifier, row in rows.items():
            _require(row["purpose"] == purposes[identifier], "purpose")
        self._helper_closure(slots)
        defaults = _plain(context.purpose_defaults)
        self._validate("PurposeModelDefaults", defaults)
        eligible = set()
        for purpose, selection in context.eligible_selections:
            plain = _plain(selection)
            self._validate("ModelSelection", plain, "selection")
            eligible.add((purpose, canonical_json(plain)))
        choices: dict[str, BindingChoice] = {}
        for identifier in order:
            slot, row = slots[identifier], rows[identifier]
            selection = row["selection"]
            source = "explicit"
            if selection is not None:
                _require(slot.override_allowed, "override")
            else:
                selection = _plain(slot.definition["settings"]["model_selection"])
                source = "configured"
            if selection is None:
                selection = defaults[purposes[identifier]]
                source = "purpose_default"
            if selection is None:
                if slot.parent_slot_id is None:
                    raise SpecialistContractError("selection")
                selection = choices[slot.parent_slot_id].selection
                source = "parent"
            self._validate("ModelSelection", selection, "selection")
            _require((purposes[identifier], canonical_json(selection)) in eligible, "eligibility")
            choices[identifier] = BindingChoice(identifier, source, selection)
        return tuple(choices[row["slot_id"]] for row in requested)
