"""Closed service SQL declarations; structure and digests do not grant authority."""

from __future__ import annotations

import hashlib
import re

from ai_support.contracts import canonical_json, strict_json
from ai_support.db.binding import validate_binding as validate_domain_binding

PREFIXES = ("case_jira_producer", "effect_control", "case_initial_writer", "case_command_control")
MAX_INTEGER = 2**53 - 1
FIELDS = {
    "schema_version",
    "deployment_id",
    "environment_id",
    "database_name",
    "domain_binding_sha256",
    *(
        prefix + suffix
        for prefix in PREFIXES
        for suffix in ("_role", "_secret_ref", "_database_access", "_pool_limit")
    ),
}


def _text(value):
    if (
        type(value) is not str
        or not 1 <= len(value) <= 512
        or "\x00" in value
        or any(0xD800 <= ord(c) <= 0xDFFF for c in value)
    ):
        raise ValueError("Bounded plain binding identity required")
    return value


def _integer(value):
    if type(value) is not int or not 1 <= value <= MAX_INTEGER:
        raise ValueError("Positive exact safe integer required")
    return value


def _domains(bindings):
    if type(bindings) is not dict or set(bindings) != {"application", "knowledge", "memory"}:
        raise ValueError("Exactly three original domain bindings required")
    result = {key: validate_domain_binding(value) for key, value in bindings.items()}
    if any(value["database_name"] != key + "_db" for key, value in result.items()):
        raise ValueError("Domain binding scope differs")
    return result


def _shape(binding, bindings, *, deployment_id):
    if type(binding) is not dict or set(binding) != FIELDS:
        raise ValueError("Closed application service binding required")
    domains = _domains(bindings)
    if type(binding["schema_version"]) is not int or binding["schema_version"] != 1:
        raise ValueError("Exact service binding schema version required")
    if (
        _text(binding["deployment_id"]) != _text(deployment_id)
        or _text(binding["database_name"]) != "application_db"
    ):
        raise ValueError("Service binding deployment or domain differs")
    _text(binding["environment_id"])
    digest = _text(binding["domain_binding_sha256"])
    if (
        re.fullmatch(r"[a-f0-9]{64}", digest) is None
        or digest != hashlib.sha256(canonical_json(domains["application"])).hexdigest()
    ):
        raise ValueError("Exact original application binding digest required")
    roles = [
        row[kind + "_role"]
        for row in domains.values()
        for kind in ("owner", "runtime", "migration")
    ]
    references = [
        row[kind + "_secret_ref"] for row in domains.values() for kind in ("runtime", "migration")
    ]
    for prefix in PREFIXES:
        role = _text(binding[prefix + "_role"])
        if re.fullmatch(r"[a-z][a-z0-9_]{0,62}", role) is None:
            raise ValueError("Safe service SQL identity required")
        roles.append(role)
        references.append(_text(binding[prefix + "_secret_ref"]))
        access = binding[prefix + "_database_access"]
        if (
            type(access) is not list
            or len(access) != 1
            or type(access[0]) is not str
            or access[0] != "application_db"
        ):
            raise ValueError("Service database access must be application-only")
        _integer(binding[prefix + "_pool_limit"])
    if len(set(roles)) != 13 or len(set(references)) != 10:
        raise ValueError("Service and original domain identities and references must differ")
    return strict_json(canonical_json(binding))


def validate_binding(binding, bindings, *, deployment_id, environment_id):
    """Match both explicit enclosing-context identities; never infer environment."""
    result = _shape(binding, bindings, deployment_id=deployment_id)
    if result["environment_id"] != _text(environment_id):
        raise ValueError("Service binding environment differs")
    return result


def validate_profile_binding(profile):
    """Pure structural/capacity check; no authenticated environment or SQL grant."""
    spec = profile["spec"]
    result = _shape(
        spec["application_service_database_binding"],
        spec["domain_databases"],
        deployment_id=profile["metadata"]["name"],
    )
    capacity = spec["capacity"]
    pools = sum(_integer(row["pool_limit"]) for row in spec["domain_databases"].values()) + sum(
        result[prefix + "_pool_limit"] for prefix in PREFIXES
    )
    if pools + _integer(capacity["reserved_critical_connections"]) > _integer(
        capacity["application_pool_limit"]
    ):
        raise ValueError("Domain and service pools exceed the shared cluster connection budget")
    return result
