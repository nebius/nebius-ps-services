"""Authenticated, reader-scoped continuations over one conversation snapshot."""

import re

from ai_support.cases.authority import integer, require, sha
from ai_support.domain import fail
from ai_support.security import seal, unseal

PURPOSE = "case-conversation-v1"


def conversation_scope(session, case_id, recovery):
    return sha(
        {
            "tenant": session["tenant_id"],
            "project": session["project_permissions"],
            "principal": session["principal_id"],
            "authorization": session["authorization_revision"],
            "expires": session["expires_at"],
            "case": case_id,
            "generation": 1,
            "recovery": recovery,
        }
    )


def parse_conversation_cursor(request, secret, current_scope):
    params = request.query_params
    if set(params) - {"limit", "cursor"} or any(len(params.getlist(k)) != 1 for k in params):
        fail(400)
    value = params.get("limit", "50")
    if re.fullmatch(r"[0-9]{1,3}", value) is None or not 1 <= int(value) <= 100:
        fail(400)
    if "cursor" not in params:
        return int(value), None
    token = params["cursor"]
    try:
        require(16 <= len(token) <= 512 and re.fullmatch(r"[A-Za-z0-9_-]+", token) is not None)
        decoded = unseal(secret, PURPOSE, token + "=" * (-len(token) % 4))
        require(type(decoded) is dict and set(decoded) == {"s", "v", "h", "a"})
        require(decoded["s"] == current_scope)
        version, high, after = (integer(decoded[k], 0) for k in ("v", "h", "a"))
        require(0 < after < high <= version)
        return int(value), (version, high, after)
    except (ValueError, TypeError, KeyError, OverflowError):
        fail(400)


def issue_conversation_cursor(secret, current_scope, snapshot, after_sequence):
    version, high = snapshot
    require(0 < integer(after_sequence) < integer(high) <= integer(version))
    token = seal(
        secret, PURPOSE, {"s": current_scope, "v": version, "h": high, "a": after_sequence}
    ).rstrip("=")
    require(len(token) <= 512)
    return token
