"""Authenticated declaration checks; no live workload or provider authority."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from jsonschema import Draft202012Validator, SchemaError, ValidationError

from ai_support import _protected_key
from ai_support.contracts import canonical_json, strict_json

_BLOB_BYTES = 1024 * 1024
_WORK_LIMIT = 2_000_000
_DIALECT = "https://json-schema.org/draft/2020-12/schema"
_COMMON = {"type", "enum", "const", "title", "description"}
_TYPE_KEYS = {
    "object": {"properties", "required", "additionalProperties"},
    "array": {"items", "minItems", "maxItems"},
    "string": {"minLength", "maxLength"},
    "number": {"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"},
    "integer": {"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"},
    "boolean": set(),
    "null": set(),
}


@dataclass(frozen=True, slots=True, repr=False)
class WorkloadIdentityDeclarations:
    profile_sha256: str
    manifest_sha256: str
    registry_sha256: str
    schema_sha256: str
    binding_references: tuple[tuple[str, str, int, str, str, str], ...]
    service_references: tuple[tuple[str, str, str], ...]
    artifact_references: tuple[tuple[str, str, str, str], ...]
    qualification_scope: str = field(default="release-publisher-adapter-contract", init=False)
    qualified_for_runtime: bool = field(default=False, init=False)


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _require(value):
    if not value:
        raise ValueError


def _index(rows, key):
    result = {}
    for row in rows:
        identity = row[key]
        _require(identity not in result)
        result[identity] = row
    return result


def _select_workload_identities(spec, registry, environment):
    """Resolve only already authenticated declarations at one private boundary."""
    try:
        bindings = _index(spec["workload_identity_bindings"], "binding_id")
        services = _index(spec["services"], "binding_id")
        adapters = _index(registry["workload_identity_adapters"], "profile_id")
        consumers = _index(registry["workload_identity_consumers"], "consumer_id")
        routes = {}
        for consumer in consumers.values():
            route = tuple(
                consumer[key]
                for key in ("destination_kind", "scope_profile_id", "capability_profile_id")
            )
            _require(route not in routes)
            _require(
                route[0] != "site" or route[2] != "nebius-iam-v1" or consumer["purpose"] == "read"
            )
            routes[route] = consumer
        for adapter in adapters.values():
            _require(type(adapter["revision"]) is int)
            _require(
                adapter["digest"]
                == _sha(canonical_json({k: v for k, v in adapter.items() if k != "digest"}))
            )
        selected = []
        for binding in bindings.values():
            _require(binding["environment_id"] == environment)
            reference = binding["adapter_profile"]
            _require(type(reference["revision"]) is int)
            adapter = adapters[reference["profile_id"]]
            consumer = consumers[binding["consumer_id"]]
            _require(adapter["release_status"] == "qualified")
            _require(all(reference[key] == adapter[key] for key in reference))
            _require(
                binding["configuration_schema_digest"] == adapter["configuration_schema_digest"]
            )
            _require(
                len(set(binding["qualification_evidence_ids"]))
                == len(binding["qualification_evidence_ids"])
                and set(binding["qualification_evidence_ids"])
                == set(adapter["qualification_evidence_ids"])
            )
            _require(
                all(
                    binding[key] == adapter[key] == consumer[key]
                    for key in ("consumer_id", "purpose")
                )
            )
            _require(adapter["destination_kind"] == consumer["destination_kind"])
            selected.append((binding, adapter, consumer))
        service_references = []
        for service in services.values():
            identity = service.get("workload_identity_binding_id")
            if identity is None:
                continue
            route = (service["kind"], service["scope_profile_id"], service["capability_profile_id"])
            consumer = routes[route]
            binding = bindings[identity]
            _require(
                not service["secret_refs"] and consumer["consumer_id"] == binding["consumer_id"]
            )
            service_references.append((service["binding_id"], identity, consumer["consumer_id"]))
        return selected, tuple(sorted(service_references))
    except (ValueError, KeyError, TypeError):
        raise ValueError("configuration_references_workload_identity_unresolved") from None


def _snapshot_workload_artifacts(value):
    if type(value) is not dict or len(value) > 120:
        raise ValueError("configuration_workload_identity_bytes")
    result = {}
    total = 0
    try:
        for identity, raw in value.items():
            _require(type(identity) is str and 0 < len(identity) <= 512 and "\x00" not in identity)
            identity.encode("utf-8", errors="strict")
            _require(type(raw) is bytes and 0 < len(raw) <= _BLOB_BYTES)
            total += len(raw)
            _require(total <= 16 * _BLOB_BYTES and len(result) < 120)
            result[identity] = raw
    except (ValueError, UnicodeError, RuntimeError):
        raise ValueError("configuration_workload_identity_bytes") from None
    return result


def _scalar(value):
    return type(value) in (str, int, float, bool, type(None)) and (
        type(value) is not str or len(value) <= 512
    )


def _finite_schema(root, cancel_event, budget):
    _require(type(root) is dict and root.get("type") == "object")
    pending = [(root, 0)]
    while pending:
        _protected_key.check_cancelled(cancel_event)
        node, depth = pending.pop()
        budget.charge(1)
        _require(type(node) is dict and depth <= 16)
        kind = node.get("type")
        _require(type(kind) is str and kind in _TYPE_KEYS)
        _require(
            not node.keys() - (_COMMON | _TYPE_KEYS[kind] | ({"$schema"} if depth == 0 else set()))
        )
        _require("$schema" not in node or node["$schema"] == _DIALECT)
        for annotation in ("title", "description"):
            _require(
                annotation not in node
                or type(node[annotation]) is str
                and len(node[annotation]) <= 4096
            )
        if "enum" in node:
            choices = node["enum"]
            _require(
                type(choices) is list
                and 0 < len(choices) <= 64
                and all(_scalar(v) for v in choices)
            )
            # Include the meta-schema's enum uniqueness comparisons as well.
            budget.charge(len(choices) * sum(_scalar_cost(v) + 1 for v in choices))
        _require("const" not in node or _scalar(node["const"]))
        if kind == "object":
            properties = node.get("properties")
            required = node.get("required")
            _require(type(properties) is dict and len(properties) <= 100)
            _require(all(type(k) is str and 0 < len(k) <= 512 for k in properties))
            _require(
                type(required) is list
                and len(required) <= 100
                and all(type(k) is str for k in required)
            )
            _require(len(set(required)) == len(required) and set(required) <= properties.keys())
            _require(node.get("additionalProperties") is False)
            budget.charge(sum(len(k) + 1 for k in (*properties, *required)))
            pending.extend((child, depth + 1) for child in properties.values())
        elif kind == "array":
            _require(type(node.get("maxItems")) is int and 0 <= node["maxItems"] <= 1000)
            _require(
                "minItems" not in node
                or type(node["minItems"]) is int
                and 0 <= node["minItems"] <= node["maxItems"]
            )
            pending.append((node.get("items"), depth + 1))
        elif kind == "string":
            _require(type(node.get("maxLength")) is int and 0 <= node["maxLength"] <= 4096)
            _require(
                "minLength" not in node
                or type(node["minLength"]) is int
                and 0 <= node["minLength"] <= node["maxLength"]
            )
        elif kind in {"number", "integer"}:
            _require(all(type(node[k]) in (int, float) for k in _TYPE_KEYS[kind] & node.keys()))
    Draft202012Validator.check_schema(root)


def _scalar_cost(value):
    return len(value) if type(value) is str else len(str(value)) if _scalar(value) else 1


class _WorkBudget:
    def __init__(self, cancel_event):
        self.remaining = _WORK_LIMIT
        self.cancel_event = cancel_event

    def charge(self, amount):
        _protected_key.check_cancelled(self.cancel_event)
        self.remaining -= amount
        _require(self.remaining >= 0)

    def validate(self, root, value):
        pending = [(root, value)]
        while pending:
            node, instance = pending.pop()
            self.charge(1)
            # The selected schema has no references, combinators or regexes.
            # Account for all visits/comparisons before the library evaluates it.
            for expected in node.get("enum", []):
                self.charge(1 + _scalar_cost(instance) + _scalar_cost(expected))
            if "const" in node:
                expected = node["const"]
                self.charge(1 + _scalar_cost(instance) + _scalar_cost(expected))
            if node["type"] == "object" and type(instance) is dict:
                properties = node["properties"]
                self.charge(sum(len(k) + 1 for k in (*properties, *node["required"], *instance)))
                _require(instance.keys() <= properties.keys())
                pending.extend((properties[k], v) for k, v in instance.items())
            elif node["type"] == "array" and type(instance) is list:
                self.charge(len(instance))
                _require(len(instance) <= node["maxItems"])
                pending.extend((node["items"], item) for item in instance)
            elif type(instance) is str:
                self.charge(len(instance))
        _protected_key.check_cancelled(self.cancel_event)
        Draft202012Validator(root).validate(value)
        _protected_key.check_cancelled(self.cancel_event)


def _check_workload_identity_artifacts(
    *,
    profile_bytes,
    raw_manifest,
    raw_registry,
    schema_snapshot,
    expected_environment_id,
    registry_artifact_id,
    artifacts,
    cancel_event,
):
    try:
        return _checked_workload_identity_artifacts(
            profile_bytes,
            raw_manifest,
            raw_registry,
            schema_snapshot,
            expected_environment_id,
            registry_artifact_id,
            artifacts,
            cancel_event,
        )
    except (
        ValueError,
        TypeError,
        KeyError,
        RecursionError,
        UnicodeError,
        SchemaError,
        ValidationError,
    ):
        raise ValueError("configuration_workload_identity_content") from None


def _checked_workload_identity_artifacts(
    profile_bytes,
    raw_manifest,
    raw_registry,
    schema_snapshot,
    environment,
    registry_artifact_id,
    artifacts,
    cancel_event,
):
    _protected_key.check_cancelled(cancel_event)
    profile, manifest, registry = (
        strict_json(raw) for raw in (profile_bytes, raw_manifest, raw_registry)
    )
    selected, services = _select_workload_identities(profile["spec"], registry, environment)
    manifest_rows = _index(manifest["artifacts"], "artifact_id")
    parsed, roles, observations = {}, {}, []
    nodes = 0
    budget = _WorkBudget(cancel_event)

    def bind(binding_id, role, identity, expected=None):
        nonlocal nodes
        _protected_key.check_cancelled(cancel_event)
        _require(identity != registry_artifact_id)
        row = manifest_rows[identity]
        _require(
            all(
                row[k] == v
                for k, v in (
                    ("origin", "first_party"),
                    ("transport", "https"),
                    ("digest_kind", "blob"),
                    ("kind", "schema" if role == "schema" else "policy"),
                    (
                        "catalog_id",
                        "schema:aep-schema" if role == "schema" else "policy:aep-policy",
                    ),
                )
            )
        )
        expected = row["digest"] if expected is None else expected
        _require(row["digest"] == expected)
        _require(identity not in roles or roles[identity] == (role, expected))
        roles[identity] = (role, expected)
        if identity not in parsed:
            raw = artifacts[identity]
            _require(_sha(raw) == expected)
            value = strict_json(raw, max_bytes=_BLOB_BYTES)
            _require(canonical_json(value) == raw)
            pending = [(value, 0)]
            while pending:
                _protected_key.check_cancelled(cancel_event)
                item, depth = pending.pop()
                nodes += 1
                _require(nodes <= 100_000 and depth <= 32)
                if type(item) is dict:
                    pending.extend((v, depth + 1) for v in item.values())
                elif type(item) is list:
                    pending.extend((v, depth + 1) for v in item)
            if role == "schema":
                _finite_schema(value, cancel_event, budget)
            elif role == "qualification":
                Draft202012Validator(
                    {**schema_snapshot[0], "$ref": "#/$defs/WorkloadIdentityAdapterQualification"}
                ).validate(value)
                _require(
                    type(value["schema_version"]) is int
                    and type(value["adapter_profile"]["revision"]) is int
                )
            else:
                _require(type(value) is dict)
            parsed[identity] = value
        observations.append((binding_id, role, identity, expected))
        return parsed[identity]

    bindings = []
    for binding, adapter, consumer in selected:
        identity = binding["binding_id"]
        schema = bind(
            identity,
            "schema",
            adapter["configuration_schema_artifact_id"],
            adapter["configuration_schema_digest"],
        )
        config = bind(
            identity,
            "configuration",
            binding["configuration_artifact_id"],
            binding["configuration_digest"],
        )
        budget.validate(schema, config)
        for evidence_id in adapter["qualification_evidence_ids"]:
            evidence = bind(identity, "qualification", evidence_id)
            _require(evidence["adapter_profile"] == binding["adapter_profile"])
            _require(
                all(
                    evidence[k] == adapter[k]
                    for k in (
                        "configuration_schema_digest",
                        "consumer_id",
                        "destination_kind",
                        "purpose",
                    )
                )
            )
        bindings.append(
            (
                identity,
                adapter["profile_id"],
                adapter["revision"],
                adapter["digest"],
                consumer["consumer_id"],
                consumer["purpose"],
            )
        )
    _require(set(parsed) == set(artifacts))
    _protected_key.check_cancelled(cancel_event)
    return WorkloadIdentityDeclarations(
        _sha(profile_bytes),
        _sha(raw_manifest),
        _sha(raw_registry),
        _sha(schema_snapshot[2]),
        tuple(sorted(bindings)),
        services,
        tuple(sorted(observations)),
    )
