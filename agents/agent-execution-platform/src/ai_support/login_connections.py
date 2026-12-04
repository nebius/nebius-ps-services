"""Pure connection policy over canonical snapshots and approved OIDC profiles.

These predicates perform no provider, credential or persistence operations.
Callers retain responsibility for tenant scope, locks and live authority.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from ai_support.contracts import ContractRegistry
from ai_support.oidc_profile import OIDCProfile


class LoginContractError(ValueError):
    """A fixed, nonsecret connection-policy rejection."""


def _require(condition: bool) -> None:
    if not condition:
        raise LoginContractError("Connection policy rejected")


def _contract(name: str, value: object) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise LoginContractError("Connection policy rejected")
    try:
        candidate = dict(value)
        ContractRegistry().validate(name, candidate)
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise LoginContractError("Connection policy rejected") from None
    return candidate


def _integer(value: object) -> None:
    # JSON Schema permits integral floats; workflow revisions never do.
    _require(type(value) is int and value >= 0)


def _snapshot(value: object) -> dict[str, Any]:
    candidate = _contract("FederationConnection", value)
    _integer(candidate["revision"])
    if candidate["active_revision"] is not None:
        _integer(candidate["active_revision"])
    _integer(candidate["credential"]["credential_generation"])
    return candidate


def _profile(profile: object, *, profile_id: str, issuer: str) -> None:
    if not isinstance(profile, OIDCProfile):
        raise LoginContractError("Connection policy rejected")
    _require(profile.data["profile_id"] == profile_id and profile.data["issuer"] == issuer)


def _timestamp(value: object) -> datetime:
    if not isinstance(value, str):
        raise LoginContractError("Connection policy rejected")
    try:
        result = datetime.fromisoformat(value)
        _require(result.tzinfo is not None and result.utcoffset() == timedelta(0))
    except (ValueError, TypeError, OverflowError):
        raise LoginContractError("Connection policy rejected") from None
    return result


def derive_callback(public_origin: str, connection_id: str) -> str:
    """Append an unambiguous identifier to the exact trusted HTTPS origin."""
    _require(
        isinstance(public_origin, str)
        and 0 < len(public_origin) <= 2048
        and public_origin.startswith("https://")
        and not any(ord(char) <= 32 or ord(char) == 127 for char in public_origin)
        and not any(char in public_origin for char in "\\?#%")
    )
    _require(
        isinstance(connection_id, str)
        and re.fullmatch(r"[A-Za-z0-9_-]{1,512}", connection_id) is not None
    )
    try:
        parts = urlsplit(public_origin)
        host = parts.hostname
        port = parts.port
        if host is None:
            raise LoginContractError("Connection policy rejected")
        _require(
            parts.scheme == "https"
            and bool(host)
            and parts.username is None
            and parts.password is None
            and not parts.path
            and not parts.query
            and not parts.fragment
            and not parts.netloc.endswith(":")
            and (port is None or port > 0)
        )
        try:
            ipaddress.ip_address(host)
        except ValueError:
            _require(
                len(host) <= 253
                and all(
                    re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
                    is not None
                    for label in host.rstrip(".").split(".")
                )
            )
    except (ValueError, TypeError):
        raise LoginContractError("Connection policy rejected") from None
    return public_origin + "/auth/callback/" + connection_id


def validate_reservation(command: object, *, profile: OIDCProfile) -> None:
    """Validate only the inert create command; never activate a connection."""
    candidate = _contract("FederationCreate", command)
    _profile(profile, profile_id=candidate["provider_profile_id"], issuer=candidate["issuer"])


def validate_revision(current: object, command: object, *, profile: OIDCProfile) -> None:
    """Require an exact revision and preserve the connection's lifetime identity."""
    snapshot = _snapshot(current)
    candidate = _contract("FederationDraftCommand", command)
    _integer(candidate["expected_revision"])
    _require(candidate["expected_revision"] == snapshot["revision"])
    _profile(profile, profile_id=candidate["provider_profile_id"], issuer=snapshot["issuer"])
    if snapshot["first_activated_at"] is not None:
        _require(candidate["client_id"] == snapshot["client_id"])


def require_login_ready(connection: object, *, profile: OIDCProfile, now: datetime) -> None:
    """Reject incomplete, stale or unqualified login metadata without side effects."""
    _require(
        isinstance(now, datetime) and now.tzinfo is not None and now.utcoffset() == timedelta(0)
    )
    snapshot = _snapshot(connection)
    _profile(profile, profile_id=snapshot["provider_profile_id"], issuer=snapshot["issuer"])
    _require(
        snapshot["state"] == "active"
        and snapshot["client_id"] is not None
        and snapshot["active_revision"] == snapshot["revision"]
        and snapshot["first_activated_at"] is not None
        and snapshot["test_receipt_id"] is not None
        and snapshot["metadata_digest"] == profile.data["metadata_digest"]
    )
    _timestamp(snapshot["first_activated_at"])
    metadata = snapshot["credential"]
    _require(
        metadata["status"] == "verified"
        and metadata["method"] == "client_secret"
        and metadata["expires_at_source"] == "administrator"
        and profile.data["client_auth_method"] == "client_secret_basic"
    )
    _require(_timestamp(metadata["expires_at"]) > now)


def public_options(connections: Iterable[object]) -> dict[str, Any]:
    """Project bounded public labels from caller-selected active connections.

    The caller owns live tenant/profile/expiry checks. This projection validates
    snapshots, rejects duplicates and never returns private connection fields.
    """
    _require(isinstance(connections, Iterable) and not isinstance(connections, (str, Mapping)))
    options: list[dict[str, str]] = []
    seen: set[str] = set()
    for connection in connections:
        _require(len(options) < 10)
        snapshot = _snapshot(connection)
        identifier, label = snapshot["identity_provider_id"], snapshot["display_name"]
        _require(
            snapshot["state"] == "active"
            and identifier not in seen
            and len(label) <= 120
            and not any(ord(char) < 32 or ord(char) == 127 for char in label)
        )
        seen.add(identifier)
        options.append({"connection_id": identifier, "display_name": label})
    return _contract("LoginConnectionOptions", {"connections": options})
