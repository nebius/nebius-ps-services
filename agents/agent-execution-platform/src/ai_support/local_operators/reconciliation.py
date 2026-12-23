"""Pure denial planning over supplied history and a nonsecret destination snapshot."""

from dataclasses import dataclass

from ai_support.contracts import canonical_json, strict_json

from .inputs import LocalOperatorError, RuntimeScope, require, revision, text
from .journal import digest, full_scope, shape
from .replay import derive_denials

_SNAPSHOT = {"format", "scope", "completed_enrollment", "operators", "enrollments"}
_OPERATOR = {"operator_id", "revision", "enabled", "active_enrollment"}
_ENROLLMENT = {
    "enrollment_id",
    "operator_id",
    "recovery_generation",
    "profile_sha256",
    "state",
    "disclosure_claimed",
    "last_counter",
    "consumed_slots",
    "bootstrap_id",
    "bootstrap_uid",
}
_STATES = {"prepared", "unknown", "custodied", "confirmed", "abandoned"}


@dataclass(frozen=True, slots=True)
class DenialPlan:
    """Immutable proposed changes, never destination admission or applied state."""

    raw: bytes

    def values(self):
        return strict_json(self.raw, max_bytes=64 * 1024 * 1024, max_nodes=128 * 16384 + 256)


def _boolean(value):
    require(type(value) is bool)


def _rows(values, fields, key, maximum):
    require(type(values) is list and len(values) <= maximum)
    rows = {}
    for value in values:
        shape(value, fields)
        identifier = text(value[key])
        require(identifier not in rows)
        rows[identifier] = value
    return rows


def _association(row):
    return {
        "bootstrap_id": row["bootstrap_id"],
        "secret_uid": row["bootstrap_uid"],
        "operator_id": row["operator_id"],
        "enrollment_id": row["enrollment_id"],
    }


def _snapshot(raw, scope, maximum, max_bytes):
    require(type(raw) is bytes and 0 < len(raw) <= max_bytes)
    value = strict_json(raw, max_bytes=max_bytes, max_nodes=32 * maximum + 64)
    shape(value, _SNAPSHOT)
    require(canonical_json(value) == raw)
    require(value["format"] == "aep.local-journal-destination-snapshot.v1")
    require(type(value["scope"]) is dict and value["scope"] == full_scope(scope))
    _boolean(value["completed_enrollment"])
    operators = _rows(value["operators"], _OPERATOR, "operator_id", maximum)
    enrollments = _rows(value["enrollments"], _ENROLLMENT, "enrollment_id", maximum)
    bootstrap_ids, bootstrap_uids = set(), set()
    for row in enrollments.values():
        require(text(row["operator_id"]) in operators)
        require(row["recovery_generation"] == scope.recovery_generation)
        require(row["profile_sha256"] == scope.profile_sha256)
        require(type(row["state"]) is str and row["state"] in _STATES)
        _boolean(row["disclosure_claimed"])
        require(
            not row["disclosure_claimed"] or row["state"] in {"custodied", "confirmed", "abandoned"}
        )
        counter = row["last_counter"]
        require(type(counter) is int)
        if counter != -1:
            revision(counter, zero=True)
        slots = row["consumed_slots"]
        require(type(slots) is list and len(slots) <= 10)
        require(all(type(slot) is int and 0 <= slot <= 9 for slot in slots))
        require(len(set(slots)) == len(slots))
        bootstrap, uid = row["bootstrap_id"], row["bootstrap_uid"]
        require((bootstrap is None) == (uid is None))
        if bootstrap is not None:
            text(bootstrap)
            text(uid)
            require(bootstrap not in bootstrap_ids and uid not in bootstrap_uids)
            bootstrap_ids.add(bootstrap)
            bootstrap_uids.add(uid)
    for row in operators.values():
        revision(row["revision"])
        _boolean(row["enabled"])
        active = row["active_enrollment"]
        if active is not None:
            text(active)
            require(active in enrollments)
            require(enrollments[active]["operator_id"] == row["operator_id"])
        if row["enabled"]:
            require(active is not None and enrollments[active]["state"] == "confirmed")
    return value, operators, enrollments


def _bindings(projection, operators, enrollments, maximum):
    source_operators = {row["operator_id"]: row for row in projection["operators"]}
    source_enrollments = {row["enrollment_id"]: row for row in projection["enrollments"]}
    associations = [
        _association(row) for row in enrollments.values() if row["bootstrap_id"] is not None
    ]
    bootstrap_ids = {row["bootstrap_id"] for row in associations}
    bootstrap_ids.update(row["bootstrap_id"] for row in projection["bootstrap_associations"])
    count = (
        len(operators.keys() | source_operators.keys())
        + len(enrollments.keys() | source_enrollments.keys())
        + len(bootstrap_ids)
    )
    require(count <= maximum)
    for identifier, row in source_enrollments.items():
        if identifier in enrollments:
            require(row["operator_id"] == enrollments[identifier]["operator_id"])
    # Every key is injective across both supplied views, including enrollment:
    # a new bootstrap ID/UID must not silently rebind an existing subject.
    indexes = {key: {} for key in ("bootstrap_id", "secret_uid", "enrollment_id")}
    for association in [*associations, *projection["bootstrap_associations"]]:
        for key, index in indexes.items():
            identifier = association[key]
            require(identifier not in index or index[identifier] == association)
            index[identifier] = association
    return source_operators, source_enrollments


def _operator_changes(operators, source_operators, source_enrollments):
    changes = []
    commitments = {
        (row["operator_id"], row["committed_revision"]): identifier
        for identifier, row in source_enrollments.items()
        if row["committed_revision"] is not None
    }
    for identifier in sorted(operators.keys() & source_operators.keys()):
        before, denial = operators[identifier], source_operators[identifier]
        active = before["active_enrollment"]
        committed = commitments.get((identifier, before["revision"]))
        # A prior deny-only plan can raise a disabled account's revision without
        # changing its active identity. Disabled rows claim no current authority.
        if committed is not None and before["enabled"]:
            require(active == committed)
        active_denial = source_enrollments.get(active)
        tombstoned = active_denial is not None and (
            active_denial["abandoned"] or active_denial["revoked_predecessor"]
        )
        disable_floor = denial["disable_revision_floor"]
        disable = (
            before["revision"] < denial["revision_floor"]
            or (disable_floor is not None and before["revision"] <= disable_floor)
            or tombstoned
        )
        after = {
            **before,
            "revision": max(before["revision"], denial["revision_floor"]),
            "enabled": before["enabled"] and not disable,
        }
        if before != after:
            changes.append({"before": before, "after": after})
    return changes


def _enrollment_changes(enrollments, source_enrollments):
    changes, representations = [], []
    for identifier, denial in sorted(source_enrollments.items()):
        before = enrollments.get(identifier)
        if denial["abandoned"] or denial["revoked_predecessor"]:
            representations.append(
                {
                    "kind": "enrollment_tombstone",
                    "enrollment_id": identifier,
                    "operator_id": denial["operator_id"],
                    "abandoned": denial["abandoned"],
                    "revoked_predecessor": denial["revoked_predecessor"],
                }
            )
        if before is None:
            continue
        after = {**before, "consumed_slots": list(before["consumed_slots"])}
        counter = denial["totp_counter_floor"]
        if counter is not None:
            after["last_counter"] = max(before["last_counter"], counter)
        after["consumed_slots"].extend(
            slot
            for slot in denial["consumed_recovery_slots"]
            if slot not in before["consumed_slots"]
        )
        if denial["disclosed"]:
            if before["state"] in {"custodied", "confirmed", "abandoned"}:
                after["disclosure_claimed"] = True
            else:
                representations.append(
                    {
                        "kind": "disclosure_state",
                        "enrollment_id": identifier,
                        "operator_id": denial["operator_id"],
                    }
                )
        if before != after:
            changes.append({"before": before, "after": after})
    return changes, representations


def plan_denials(
    scope,
    binding,
    *,
    pin,
    head,
    head_version,
    entries_descending,
    destination,
    max_entries,
    max_bytes,
    max_subjects,
    max_destination_bytes,
    max_output_bytes,
):
    """Propose monotonic restrictions; supplied inputs confer no application authority."""
    try:
        for value, minimum, maximum in (
            (max_entries, 0, 4096),
            (max_bytes, 1, 16 * 1024 * 1024),
            (max_subjects, 0, 16384),
            (max_destination_bytes, 1, 16 * 1024 * 1024),
            (max_output_bytes, 1, 64 * 1024 * 1024),
        ):
            require(type(value) is int and minimum <= value <= maximum)
        require(type(scope) is RuntimeScope)
        snapshot, operators, enrollments = _snapshot(
            destination, scope, max_subjects, max_destination_bytes
        )
        projection = derive_denials(
            scope,
            binding,
            pin=pin,
            head=head,
            head_version=head_version,
            entries_descending=entries_descending,
            max_entries=max_entries,
            max_bytes=max_bytes,
        ).values()
        source_operators, source_enrollments = _bindings(
            projection, operators, enrollments, max_subjects
        )
        enrollment_changes, representations = _enrollment_changes(enrollments, source_enrollments)
        for association in projection["bootstrap_associations"]:
            existing = enrollments.get(association["enrollment_id"])
            if existing is None or existing["bootstrap_id"] is None:
                representations.append({"kind": "bootstrap_association", **association})
        completed = snapshot["completed_enrollment"] or any(
            row["committed_revision"] is not None for row in source_enrollments.values()
        )
        raw = canonical_json(
            {
                "format": "aep.local-journal-denial-plan.v1",
                "scope": full_scope(scope),
                "destination_sha256": digest(destination),
                "source_denials": projection,
                "limits": {
                    "max_subjects": max_subjects,
                    "max_destination_bytes": max_destination_bytes,
                    "max_output_bytes": max_output_bytes,
                },
                "changes": {
                    "operators": _operator_changes(operators, source_operators, source_enrollments),
                    "enrollments": enrollment_changes,
                    "completed_enrollment": {
                        "before": snapshot["completed_enrollment"],
                        "after": completed,
                    },
                },
                "missing_operators": sorted(source_operators.keys() - operators.keys()),
                "missing_enrollments": sorted(source_enrollments.keys() - enrollments.keys()),
                "requires_representation": representations,
                "applied": False,
                "destination_authenticated": False,
                "source_history_complete": False,
                "recovery_authorized": False,
            }
        )
        require(len(raw) <= max_output_bytes)
        return DenialPlan(raw)
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        raise LocalOperatorError("Journal denial reconciliation rejected") from None
