"""Closed migration journal actions; no connection or original-admission authority."""

from ai_support.contracts import canonical_json

from .inputs import require, text
from .installation import insert_journal_pin, read_platform
from .journal import shape
from .journal_transactions import DATA_BYTES, RESULT_BYTES, JournalTransactions
from .mutation_seal import execute as execute_seal
from .mutation_seal import validate_observation

ACTION_FIELDS = {
    "seal": set(),
    "seal-observe": set(),
    "attachment-admit": set(),
    "attach": set(),
    "pin": set(),
    "reserve": {"request"},
    "settle": {"operation_id", "request", "receipt"},
}


def validate_action(action, data):
    require(type(action) is str and action in ACTION_FIELDS)
    shape(data, ACTION_FIELDS[action])
    require(len(canonical_json(data)) <= DATA_BYTES)
    if action == "settle":
        text(data["operation_id"])
    return data


def original_pin_state(connection, payload):
    """Exact original anchor is mandatory even when a secondary pin is absent."""
    origin = payload["origin"]
    identity = origin["identity"]
    key = identity["deployment_id"], identity["environment_id"]
    anchor = read_platform(connection, key)
    require(
        anchor is not None
        and anchor["recovery_generation"] == identity["recovery_generation"]
        and anchor["original_installation"] == origin
    )
    pins = connection.execute(
        "SELECT recovery_generation,record FROM aep.local_journal_pins WHERE deployment_id=%s AND environment_id=%s",
        key,
    ).fetchall()
    if not pins:
        return "absent"
    require(
        len(pins) == 1
        and pins[0]["recovery_generation"] == identity["recovery_generation"]
        and pins[0]["record"] == payload["pin_record"]
    )
    return "present"


def execute(connection, payload, action, data):
    """Caller holds schema/platform locks and has checked fixed migration identity."""
    validate_action(action, data)
    if action in {"seal", "seal-observe"}:
        return execute_seal(connection, payload, action)
    state = original_pin_state(connection, payload)
    owner = JournalTransactions.from_payload(payload)
    pin_record = payload["pin_record"]
    if action == "attachment-admit":
        return {"pin_state": state, "pin_record": pin_record}
    if action == "attach":
        if state == "absent":
            insert_journal_pin(
                connection, owner.scope.key(), owner.scope.recovery_generation, pin_record
            )
        require(original_pin_state(connection, payload) == "present")
        owner.pin(connection, pin_record)
        return {"pin_record": pin_record}
    require(state == "present")
    owner.pin(connection, pin_record)
    if action == "pin":
        return {"pin_record": pin_record}
    request = data["request"]
    operation_id = owner.freeze_request(request, pin_record["pin"])
    if action == "reserve":
        require(owner.claim(connection, operation_id, "freeze", request))
        return {"operation_id": operation_id, "request": request}
    require(data["operation_id"] == operation_id)
    owner.freeze_receipt(operation_id, request, data["receipt"], pin_record["pin"])
    # The retained closed freeze request must equal the locked row's request.
    # Publication requests have a different closed grammar and cannot pass.
    return owner.settle(connection, operation_id, data["receipt"], request=request)


def validate_result(payload, action, data, result):
    validate_action(action, data)
    require(type(result) is dict and len(canonical_json(result)) <= RESULT_BYTES)
    if action in {"seal", "seal-observe"}:
        validate_observation(payload, result)
        if action == "seal":
            require(result["state"] == "sealed")
        return result
    owner = JournalTransactions.from_payload(payload)
    pin = payload["pin_record"]["pin"]
    if action == "attachment-admit":
        shape(result, {"pin_state", "pin_record"})
        require(result["pin_state"] in {"absent", "present"})
        require(result["pin_record"] == payload["pin_record"])
    elif action in {"attach", "pin"}:
        shape(result, {"pin_record"})
        require(result["pin_record"] == payload["pin_record"])
    elif action == "reserve":
        shape(result, {"operation_id", "request"})
        require(result["request"] == data["request"])
        require(result["operation_id"] == owner.freeze_request(data["request"], pin))
    else:
        shape(result, {"state"})
        require(result["state"] == "verified")
        owner.freeze_receipt(data["operation_id"], data["request"], data["receipt"], pin)
    return result
