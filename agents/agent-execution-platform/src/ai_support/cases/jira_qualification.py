"""Detached Case Jira records and structural joins; never current authority.

The protected publisher supplies genuine qualification and current heads. This
module only compares bounded supplied records. It performs no provider I/O.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import ClassVar

from jsonschema import Draft202012Validator, FormatChecker, SchemaError, ValidationError, validators
from referencing import Registry, Resource
from referencing.exceptions import Unresolvable
from referencing.jsonschema import DRAFT202012

from ai_support.configuration import _tool_definition_identities
from ai_support.contracts import ContractRegistry, canonical_json, strict_json

MAX_INTEGER = 2**53 - 1
RECORD_LIMIT = 256 * 1024
WORKING_LIMIT = 4 * 1024 * 1024
_REGISTRY = ContractRegistry()
_STRICT = validators.extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine(
        "integer", lambda checker, instance: type(instance) is int
    ),
)
_VALIDATORS = {}
_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z")


class CaseJiraError(ValueError):
    """Supplied Case Jira records are malformed or ineligible."""


def require(condition):
    if not condition:
        raise CaseJiraError("Case Jira input unavailable")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def digest(value):
    return sha(canonical_json(value))


def without(value, field):
    return {key: item for key, item in value.items() if key != field}


def integer(value, minimum=1, maximum=MAX_INTEGER):
    require(type(value) is int and minimum <= value <= maximum)
    return value


def identifier(value):
    require(type(value) is str and 1 <= len(value) <= 512 and "\0" not in value)
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        raise CaseJiraError("Case Jira input unavailable") from None
    return value


def instant(value):
    require(type(value) is str and _TIME.fullmatch(value) is not None)
    try:
        parsed = datetime.fromisoformat(value)
        require(parsed.tzinfo is UTC and parsed.strftime("%Y-%m-%dT%H:%M:%S.%fZ") == value)
        return parsed
    except ValueError:
        raise CaseJiraError("Case Jira input unavailable") from None


def json_bytes(value, limit=RECORD_LIMIT, *, existing=False):
    """Bound structure and built-in types before canonical hashing or detaching."""
    pending, count = [(value, 0)], 0
    while pending:
        item, depth = pending.pop()
        count += 1
        require(depth <= 32 and count <= 100000)
        kind = type(item)
        if kind is dict:
            require(all(type(key) is str for key in item))
            for key in item:
                try:
                    key.encode("utf-8", errors="strict")
                except UnicodeError:
                    raise CaseJiraError("Case Jira input unavailable") from None
            pending.extend((child, depth + 1) for child in item.values())
        elif kind is list:
            pending.extend((child, depth + 1) for child in item)
        elif kind is int:
            require(-MAX_INTEGER <= item <= MAX_INTEGER)
        elif kind is str:
            try:
                item.encode("utf-8", errors="strict")
            except UnicodeError:
                raise CaseJiraError("Case Jira input unavailable") from None
        else:
            require(item is None or kind is bool or (existing and kind is float))
    try:
        raw = canonical_json(value)
    except ValueError:
        raise CaseJiraError("Case Jira input unavailable") from None
    require(len(raw) <= limit)
    return raw


def parse(raw, limit=RECORD_LIMIT, *, canonical=True, existing=False):
    require(type(raw) is bytes and 0 < len(raw) <= limit)
    try:
        value = strict_json(raw, max_bytes=limit)
    except (ValueError, TypeError, RecursionError, UnicodeError):
        raise CaseJiraError("Case Jira input unavailable") from None
    encoded = json_bytes(value, limit, existing=existing)
    require(not canonical or raw == encoded)
    return value


def validate(definition, value):
    try:
        if definition not in _VALIDATORS:
            _VALIDATORS[definition] = _STRICT(
                {**_REGISTRY.schema, "$ref": "#/$defs/" + definition},
                registry=Registry(),
                format_checker=FormatChecker(),
            )
        _VALIDATORS[definition].validate(value)
    except (ValidationError, Unresolvable, ValueError):
        raise CaseJiraError("Case Jira input unavailable") from None


def at(value, path):
    for key in path:
        require(type(value) is dict and key in value)
        value = value[key]
    return value


def insert(value, path, leaf):
    parent = at(value, path[:-1])
    require(type(parent) is dict and path[-1] not in parent)
    parent[path[-1]] = leaf


def disjoint(paths):
    for index, left in enumerate(paths):
        for right in paths[index + 1 :]:
            require(left[: len(right)] != right and right[: len(left)] != left)


def artifact_scope(artifact, record):
    validate("Artifact", artifact)
    integer(artifact["bytes"], 0)
    for name in ("tenant_id", "application_project_id"):
        require(artifact[name] == record[name])


def _mapping(capability, scope):
    mapping = capability["mapping"]
    static = capability["create_static_arguments"]
    create_paths = [
        mapping["create_" + field + "_path"]
        for field in ("site", "project", "issue_type", "summary", "correlation")
    ]
    reviewed = mapping["reviewed_fields"]
    disjoint(create_paths + [row["create_path"] for row in reviewed])
    disjoint(
        [
            mapping["item_" + field + "_path"]
            for field in ("issue_id", "site", "project", "issue_type", "summary", "correlation")
        ]
        + [row["item_path"] for row in reviewed]
    )
    disjoint(
        [
            mapping["readback_" + field + "_path"]
            for field in ("items", "total_count", "next_cursor")
        ]
    )
    for field in ("site", "project", "issue_type"):
        require(at(static, mapping["create_" + field + "_path"]) == scope[field + "_id"])
    for field in ("summary", "correlation"):
        parent = at(static, mapping["create_" + field + "_path"][:-1])
        require(type(parent) is dict and mapping["create_" + field + "_path"][-1] not in parent)
    read_path = mapping["readback_correlation_argument_path"]
    read_parent = at(capability["readback_static_arguments"], read_path[:-1])
    require(type(read_parent) is dict and read_path[-1] not in read_parent)
    reviewed_paths = {tuple(path) for path in create_paths[:3]}
    for row in reviewed:
        at(static, row["create_path"])
        reviewed_paths.add(tuple(row["create_path"]))
    pending = [(static, ())]
    while pending:
        node, path = pending.pop()
        if path in reviewed_paths:
            continue
        require(type(node) is dict and bool(node))
        pending.extend((child, (*path, key)) for key, child in node.items())


@dataclass(frozen=True, slots=True, repr=False)
class _Record:
    canonical_bytes: bytes
    definition: ClassVar[str]
    limit: ClassVar[int] = RECORD_LIMIT

    def __post_init__(self):
        value = parse(self.canonical_bytes, self.limit)
        validate(self.definition, value)
        self._check(value)

    def _check(self, value):
        pass

    @classmethod
    def from_mapping(cls, value):
        return cls(json_bytes(value, cls.limit))

    @property
    def record(self):
        return parse(self.canonical_bytes, self.limit)


@dataclass(frozen=True, slots=True, repr=False)
class CaseJiraQualification(_Record):
    definition: ClassVar[str] = "CaseJiraQualification"

    def _check(self, value):
        require(value["qualification_digest"] == digest(without(value, "qualification_digest")))
        scope, capability = value["scope"], value["capability"]
        require(scope["digest"] == digest(without(scope, "digest")))
        require(capability["digest"] == digest(without(capability, "digest")))
        identity = {
            key: value[key]
            for key in ("tenant_id", "application_project_id", "deployment_id", "environment_id")
        }
        identity.update(
            schema_version=1,
            kind="case_jira_qualification_id",
            destination_binding_id=value["destination"]["destination_binding_id"],
        )
        require(value["qualification_id"] == digest(identity))
        require(
            instant(value["observed_at"])
            <= instant(value["published_at"])
            < instant(value["expires_at"])
        )
        artifact_scope(value["verification_artifact"], value)
        artifact_scope(capability["cost"]["pricing_artifact"], value)
        limits = capability["limits"]
        require(limits["active_creates"] < limits["active_transports"])
        _mapping(capability, scope)


@dataclass(frozen=True, slots=True, repr=False)
class CaseJiraQualificationHead(_Record):
    definition: ClassVar[str] = "CaseJiraQualificationHead"

    def _check(self, value):
        instant(value["updated_at"])


@dataclass(frozen=True, slots=True, repr=False)
class CaseJiraAuthoritySnapshot(_Record):
    definition: ClassVar[str] = "CaseJiraAuthoritySnapshot"

    def _check(self, value):
        instant(value["producer_enrollment_expires_at"])
        if value["source_expires_at"] is not None:
            instant(value["source_expires_at"])


@dataclass(frozen=True, slots=True, repr=False, init=False)
class SchemaDocument:
    _artifact_bytes: bytes
    raw_bytes: bytes

    def __init__(self, *, artifact, raw_bytes):
        frozen = json_bytes(artifact)
        validate("Artifact", artifact)
        require(type(raw_bytes) is bytes and 0 < len(raw_bytes) <= RECORD_LIMIT)
        require(
            integer(artifact["bytes"]) == len(raw_bytes) and artifact["sha256"] == sha(raw_bytes)
        )
        object.__setattr__(self, "_artifact_bytes", frozen)
        object.__setattr__(self, "raw_bytes", raw_bytes)
        self.validator()

    @property
    def artifact(self):
        return parse(self._artifact_bytes)

    def validator(self):
        schema = parse(self.raw_bytes, canonical=False, existing=True)
        try:
            Draft202012Validator.check_schema(schema)
            registry = Registry()
            resolver = registry.resolver_with_root(Resource(schema, DRAFT202012))
            pending = [schema]
            while pending:
                node = pending.pop()
                if type(node) is dict:
                    if "$schema" in node:
                        require(node["$schema"] == "https://json-schema.org/draft/2020-12/schema")
                    for keyword in ("$ref", "$dynamicRef"):
                        if keyword in node:
                            require(type(node[keyword]) is str and node[keyword].startswith("#"))
                            resolver.lookup(node[keyword])
                    pending.extend(node.values())
                elif type(node) is list:
                    pending.extend(node)
            return Draft202012Validator(schema, registry=registry, format_checker=FormatChecker())
        except (SchemaError, Unresolvable, ValueError, RecursionError, re.error):
            raise CaseJiraError("Case Jira schema unavailable") from None

    def validate(self, value):
        try:
            self.validator().validate(value)
        except (ValidationError, Unresolvable, ValueError, RecursionError, re.error):
            raise CaseJiraError("Case Jira schema unavailable") from None


def unique(rows, field):
    result = {}
    for row in rows:
        identity = identifier(row[field])
        require(identity not in result)
        result[identity] = row
    return result


def same(value, expected, pairs):
    for left, right in pairs:
        require(value[left] == expected[right])


def supplied_eligibility(
    qualification, head, profile, registry, connection, identity, authority, schemas, now
):
    """Compare supplied declarations; callers separately authenticate every owner."""
    q, h, a = qualification.record, head.record, authority.record
    d, e, scope, capability = q["destination"], q["execution"], q["scope"], q["capability"]
    same(
        h,
        q,
        [
            (key, key)
            for key in (
                "tenant_id",
                "application_project_id",
                "deployment_id",
                "environment_id",
                "recovery_generation",
                "qualification_id",
                "qualification_digest",
                "qualification_generation",
            )
        ],
    )
    require(h["destination_binding_id"] == d["destination_binding_id"])
    for part in ("scope", "capability"):
        require(
            h[part + "_generation"] == q[part]["generation"]
            and h[part + "_digest"] == q[part]["digest"]
        )
    require(
        instant(q["published_at"]) <= instant(h["updated_at"]) <= now < instant(q["expires_at"])
    )
    require(
        a["recovery_generation"] == q["recovery_generation"] and a["cancellation_generation"] == 0
    )
    spec = profile["spec"]
    require(profile["metadata"]["name"] == q["deployment_id"])
    same(spec, q, [(key, key) for key in ("configuration_digest", "release_manifest_digest")])
    require(
        spec["policy_bundle_digest"]
        == registry["digest"]
        == digest(
            {key: val for key, val in registry.items() if key not in {"digest", "signature_ref"}}
        )
    )
    policies = unique(registry["policies"], "policy_id")
    require(a["policy_id"] in policies)
    policy = policies[a["policy_id"]]
    require(policy["digest"] == a["policy_digest"])
    template_id = e["action_template_id"]
    require(template_id not in policy["prohibited_action_ids"])
    require(template_id not in policy["human_gated_action_ids"])
    require(template_id in policy["allowed_action_template_ids"])
    require(d["residency"] in policy["data_residency"])
    require(
        integer(policy["max_cost_microunits"], 0)
        >= capability["cost"]["worst_case_cost_microunits"]
    )
    selected = {}
    for name, rows, field, wanted, pin in [
        ("template", registry["actions"], "template_id", template_id, e["action_template_digest"]),
        (
            "binding",
            spec["services"],
            "binding_id",
            d["destination_binding_id"],
            d["service_binding_digest"],
        ),
        (
            "integration",
            spec["integration_profiles"],
            "profile_id",
            d["integration_profile_id"],
            d["integration_profile_digest"],
        ),
        (
            "auth",
            registry["authentication_profiles"],
            "profile_id",
            d["authentication_profile_id"],
            d["authentication_profile_digest"],
        ),
        (
            "server",
            registry["mcp_servers"],
            "server_id",
            e["mcp_server_id"],
            e["mcp_server_digest"],
        ),
    ]:
        catalog = unique(rows, field)
        require(wanted in catalog and digest(catalog[wanted]) == pin)
        selected[name] = catalog[wanted]
    template, binding, integration, auth, server = (
        selected[key] for key in ("template", "binding", "integration", "auth", "server")
    )
    require(
        sum(row["kind"] == "jira" for row in spec["services"]) == 1 and binding["kind"] == "jira"
    )
    require(
        sum(row["binding_id"] == binding["binding_id"] for row in spec["integration_profiles"]) == 1
    )
    require(
        template["approval_requirement"] == "service_policy"
        and template["effect_class"] == "mutation"
    )
    require(
        template["remote_idempotency"] == "reconcile_only"
        and template["compensation_template_id"] is None
    )
    require(template["executor_id"] == integration["writer_route_id"] == e["writer_route_id"])
    require(template["readback_adapter_id"] == e["readback_adapter_id"])
    require(
        integer(template["max_duration_seconds"], 1, 20)
        >= capability["limits"]["create_timeout_seconds"]
    )
    same(
        binding,
        d,
        [(key, key) for key in ("scope_profile_id", "capability_profile_id", "residency")],
    )
    same(
        integration,
        d,
        [
            ("binding_id", "destination_binding_id"),
            ("connection_id", "connection_id"),
            ("authentication_profile_id", "authentication_profile_id"),
        ],
    )
    same(
        integration,
        e,
        [(key, key) for key in ("mcp_server_id", "protocol_revision", "tool_schema_digest")],
    )
    require(integration["transport"] in {"stdio", "streamable_http"})
    require(
        server["transport"] == integration["transport"]
        and server["protocol_revision"] == integration["protocol_revision"]
    )
    mode = integration["auth_profile"]
    require(mode in {"service_api_key", "service_oauth", "delegated_oauth", "github_app"})
    require(
        mode == auth["auth_profile"] == connection["auth_profile"]
        and mode in server["auth_profiles"]
    )
    target = {"kind": "mcp", "definition_id": e["mcp_server_id"]}
    require(auth["target"] == connection["target"] == target)
    require(d["destination_binding_id"] in auth["allowed_destination_binding_ids"])
    require(
        scope["project_id"] in auth["allowed_resource_ids"]
        and scope["project_id"] in identity["approved_resources"]
    )
    require(
        set(connection["granted_scopes"])
        <= set(auth["scope_ceiling"]) & set(identity["approved_permissions"])
    )
    require(
        connection["state"] == "active"
        and not connection["blocking_codes"]
        and connection["owner_scope"] == identity["owner_scope"] == "project"
    )
    require(identity["verification_state"] == "verified")
    for record in (connection, identity):
        same(
            record,
            q,
            [(key, key) for key in ("tenant_id", "application_project_id", "environment_id")],
        )
    same(
        connection,
        d,
        [
            ("connection_id", "connection_id"),
            ("generation", "connection_generation"),
            ("authorization_generation", "authorization_generation"),
            ("credential_generation", "credential_generation"),
            ("destination_binding_id", "destination_binding_id"),
            ("integration_profile_id", "integration_profile_id"),
            ("authentication_profile_id", "authentication_profile_id"),
            ("identity_id", "identity_id"),
        ],
    )
    require(connection["approved_configuration_digest"] == q["configuration_digest"])
    same(
        identity,
        d,
        [
            ("identity_id", "identity_id"),
            ("generation", "identity_generation"),
            ("intent_digest", "identity_intent_digest"),
        ],
    )
    require(
        integration["identity_binding"]
        == {
            "identity_id": d["identity_id"],
            "generation": d["identity_generation"],
            "intent_digest": d["identity_intent_digest"],
        }
    )
    require(
        connection["verified_subject"] == identity["provider_subject"]
        and connection["verified_provider_tenant"] == identity["provider_tenant"]
    )
    for key in ("generation", "authorization_generation", "credential_generation"):
        integer(connection[key])
    integer(identity["generation"])
    try:
        tools = _tool_definition_identities(registry["tools"])
    except ValueError:
        raise CaseJiraError("Case Jira input unavailable") from None
    selected_ids = integration["tool_definition_ids"]
    require(len(selected_ids) == len(set(selected_ids)))
    require(e["create_tool_id"] != e["readback_tool_id"])
    for operation in ("create", "readback"):
        tool_id = e[operation + "_tool_id"]
        require(tool_id in tools and tool_id in selected_ids)
        tool = tools[tool_id]
        require(digest(tool) == e[operation + "_tool_digest"])
        require(
            tool["kind"] == "mcp"
            and tool["server_id"] == e["mcp_server_id"]
            and tool["authorization_policy_id"] == policy["policy_id"]
        )
        if operation == "create":
            require(
                tool["effect_class"] == "effect"
                and tool["action_template_id"] == template_id
                and tool["execution_route_id"] == e["writer_route_id"]
            )
            require(template["parameter_schema_digest"] == tool["input_schema_digest"])
        else:
            require(
                tool["effect_class"] == "passive_read"
                and tool["action_template_id"] is None
                and tool["name"] in integration["allowed_read_tools"]
            )
            require(tool["execution_route_id"] == e["readback_adapter_id"])
        for direction in ("input", "output"):
            document = schemas[operation + "_" + direction]
            artifact = document.artifact
            artifact_scope(artifact, q)
            require(artifact["artifact_id"] == tool[direction + "_schema_artifact_id"])
            require(
                artifact["sha256"]
                == tool[direction + "_schema_digest"]
                == e[operation + "_" + direction + "_schema_digest"]
            )
        ceiling = capability["limits"][
            "create_timeout_seconds" if operation == "create" else "read_entry_timeout_seconds"
        ]
        require(integer(tool["limits"]["deadline_seconds"]) >= ceiling)
        require(integer(integration["deadline_seconds"]) >= ceiling)
    return policy
