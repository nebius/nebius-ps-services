"""Pure correspondence of authenticated native declarations, never current authority.

The private callers own original signatures and the borrowed complete schema.
No endpoint, request content, credential, or mutable declaration escapes in a result.
"""

from __future__ import annotations

import hashlib
import ipaddress
import re
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, NoReturn

from jsonschema import Draft202012Validator, FormatChecker, ValidationError, validators

from ai_support._protected_key import check_cancelled
from ai_support.configuration_references import (
    _integration_binding_authentication,
    _registry_correspondence,
)
from ai_support.contracts import canonical_json, strict_json
from ai_support.credential_connections.configuration_validation import (
    _validate_connection_text,
    _validate_smtp_configuration,
)

if TYPE_CHECKING:
    from threading import Event

_DOCUMENT_BYTES = 1024 * 1024
_TOTAL_BYTES = 16 * _DOCUMENT_BYTES
_NODES = 100_000
_Validator = validators.extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine(
        "integer", lambda checker, value: type(value) is int
    ),
)
_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})
_LITERAL = re.compile(r"[A-Za-z0-9._~-]{1,128}")
_PARAMETER = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
_HASH = re.compile(r"[a-f0-9]{64}")
_DNS_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")


@dataclass(frozen=True, slots=True, repr=False)
class _NativeRequestBytes:
    connection_id: str
    request_bytes: bytes
    request_sha256: str


@dataclass(frozen=True, slots=True, repr=False)
class _NativeConnectionRequests:
    entries: tuple[_NativeRequestBytes, ...]
    total_bytes: int


@dataclass(frozen=True, slots=True, repr=False)
class _NativeToolReference:
    tool_id: str
    tool_definition_sha256: str
    tool_effect_class: str
    execution_route_id: str
    authorization_policy_id: str
    authorization_policy_sha256: str
    action_template_id: str | None
    action_template_sha256: str | None
    action_target_type: str | None
    executor_id: str | None
    action_effect_class: str | None
    approval_requirement: str | None
    remote_idempotency: str | None
    operations_sha256: str
    operation_count: int


@dataclass(frozen=True, slots=True, repr=False)
class _NativeArtifactReference:
    owner_kind: str
    owner_id: str
    field: str
    artifact_id: str
    artifact_sha256: str
    artifact_kind: str
    digest_kind: str


@dataclass(frozen=True, slots=True, repr=False)
class _NativeSmtpProfileReference:
    profile_id: str
    revision: int
    profile_sha256: str


@dataclass(frozen=True, slots=True, repr=False)
class _NativeProfileReference:
    profile_id: str
    transport: str
    purpose: str
    target_kind: str
    target_definition_id: str
    protocol_revision: str
    definition_sha256: str
    binding_id: str
    binding_sha256: str
    authentication_profile_id: str
    authentication_profile_sha256: str
    connection_id: str
    connection_request_sha256: str
    application_project_id: str
    environment_id: str
    identity_binding: tuple[str, int, str] | None
    destination_sha256: str
    smtp_profile: _NativeSmtpProfileReference | None
    tools: tuple[_NativeToolReference, ...]


@dataclass(frozen=True, slots=True, repr=False)
class _NativeProtocolReferences:
    selection: str
    payload_sha256: str
    manifest_sha256: str
    registry_sha256: str
    registry_content_sha256: str
    registry_artifact_id: str
    profiles: tuple[_NativeProfileReference, ...]
    artifact_references: tuple[_NativeArtifactReference, ...]
    remaining_native_profile_ids: tuple[str, ...]
    unchecked_current_authority_profile_ids: tuple[str, ...]
    scope: str = field(default="native-protocol-declaration-correspondence", init=False)
    qualified_for_runtime: bool = field(default=False, init=False)

    @property
    def correspondence_sha256(self) -> str:
        """Bounded declaration identity; never an admission or activation token."""
        return _sha(_encode_correspondence(self))


def _fail(suffix: str) -> NoReturn:
    raise ValueError("configuration_protocol_references_" + suffix) from None


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _row_sha(row) -> str:
    return _sha(canonical_json(row))


def _id(value, reason="schema") -> str:
    if type(value) is not str or not 0 < len(value) <= 512 or "\x00" in value:
        _fail(reason)
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        _fail(reason)
    return value


def _request_bytes(raw):
    if type(raw) is not bytes or not 0 < len(raw) <= _DOCUMENT_BYTES:
        _fail("request_bytes")


def _snapshot_native_connection_requests(
    *, raw_native_connection_requests_by_connection_id: object, cancel_event: Event
) -> _NativeConnectionRequests:
    check_cancelled(cancel_event)
    value = raw_native_connection_requests_by_connection_id
    if type(value) is not dict:
        _fail("request_map")
    if len(value) > 30:
        _fail("request_limit")
    try:
        captured = tuple(value.items())
    except RuntimeError:
        _fail("request_map")
    if len(captured) > 30:
        _fail("request_limit")
    entries = []
    total = 0
    for connection_id, raw in captured:
        check_cancelled(cancel_event)
        _id(connection_id, "request_key")
        _request_bytes(raw)
        total += len(raw)
        if total > _TOTAL_BYTES:
            _fail("request_limit")
        entries.append(_NativeRequestBytes(connection_id, raw, _sha(raw)))
    result = _NativeConnectionRequests(
        tuple(sorted(entries, key=lambda row: row.connection_id)), total
    )
    check_cancelled(cancel_event)
    return result


def _requests(value, cancel_event):
    """Recheck private snapshots: construction alone authenticates nothing."""
    check_cancelled(cancel_event)
    if type(value) is not _NativeConnectionRequests:
        _fail("request_map")
    try:
        entries, declared_total = value.entries, value.total_bytes
    except AttributeError:
        _fail("request_map")
    if type(entries) is not tuple or type(declared_total) is not int:
        _fail("request_map")
    if len(entries) > 30:
        _fail("request_limit")
    result = {}
    total = 0
    for row in entries:
        check_cancelled(cancel_event)
        if type(row) is not _NativeRequestBytes:
            _fail("request_map")
        if any(
            not hasattr(row, name) for name in ("connection_id", "request_bytes", "request_sha256")
        ):
            _fail("request_map")
        _id(row.connection_id, "request_key")
        _request_bytes(row.request_bytes)
        if (
            type(row.request_sha256) is not str
            or _HASH.fullmatch(row.request_sha256) is None
            or row.request_sha256 != _sha(row.request_bytes)
            or row.connection_id in result
        ):
            _fail("request_map")
        result[row.connection_id] = row
        total += len(row.request_bytes)
        if total > _TOTAL_BYTES:
            _fail("request_limit")
    if total != declared_total:
        _fail("request_map")
    return result


def _walk(value, cancel_event):
    pending = [(value, 0)]
    count = 0
    while pending:
        check_cancelled(cancel_event)
        item, depth = pending.pop()
        count += 1
        if depth > 32 or count > _NODES:
            _fail("json")
        if type(item) is dict:
            for key in item:
                check_cancelled(cancel_event)
                try:
                    _validate_connection_text(key)
                except ValueError:
                    _fail("schema")
            pending.extend((child, depth + 1) for child in item.values())
        elif type(item) is list:
            pending.extend((child, depth + 1) for child in item)
        elif type(item) is str:
            try:
                _validate_connection_text(item)
            except ValueError:
                _fail("schema")
    return count


def _json(raw, cancel_event):
    check_cancelled(cancel_event)
    if type(raw) is not bytes or not 0 < len(raw) <= _DOCUMENT_BYTES:
        _fail("json")
    try:
        value = strict_json(raw, max_bytes=_DOCUMENT_BYTES, max_nodes=_NODES)
        encoded = canonical_json(value)
    except (ValueError, TypeError, RecursionError, UnicodeError):
        _fail("json")
    check_cancelled(cancel_event)
    if encoded != raw:
        _fail("canonical")
    return value, _walk(value, cancel_event)


def _validate(name, value, schema, cancel_event):
    check_cancelled(cancel_event)
    if type(schema) is not dict or name not in schema.get("$defs", {}):
        _fail("schema")
    try:
        _Validator({**schema, "$ref": "#/$defs/" + name}, format_checker=FormatChecker()).validate(
            value
        )
    except (ValidationError, KeyError, TypeError, RecursionError, ValueError):
        _fail("schema")
    check_cancelled(cancel_event)


def _rows(value, maximum):
    if type(value) is not list:
        _fail("schema")
    if len(value) > maximum:
        _fail("limit")
    return value


def _index(rows, identity_field, name, schema, cancel_event):
    result = {}
    for row in rows:
        _validate(name, row, schema, cancel_event)
        identity = _id(row[identity_field])
        if identity in result:
            _fail("duplicate")
        result[identity] = row
    return result


def _operation(operation, cancel_event):
    check_cancelled(cancel_event)
    _id(operation["operation_id"])
    if operation["method"] not in _METHODS:
        _fail("operation")
    parameters = set()
    for segment in operation["path_segments"]:
        check_cancelled(cancel_event)
        if set(segment) == {"literal"}:
            value = segment["literal"]
            if _LITERAL.fullmatch(value) is None or value in {".", ".."}:
                _fail("operation")
        elif set(segment) == {"parameter"}:
            value = segment["parameter"]
            if _PARAMETER.fullmatch(value) is None or value in parameters:
                _fail("operation")
            parameters.add(value)
        else:
            _fail("operation")
    queries = operation["query_parameter_names"]
    if len(set(queries)) != len(queries) or any(
        _LITERAL.fullmatch(name) is None for name in queries
    ):
        _fail("operation")


def _definition_key(row):
    return (
        row["target"]["kind"],
        row["target"]["definition_id"],
        row["transport"],
        row["protocol_revision"],
    )


def _catalog(rows, schema, cancel_event):
    definitions = {}
    binding_count = operation_count = 0
    distinct_tools = set()
    for row in _rows(rows, 100):
        _validate("NativeProtocolDefinition", row, schema, cancel_event)
        _id(row["target"]["definition_id"])
        _id(row["protocol_revision"])
        key = _definition_key(row)
        if key in definitions:
            _fail("duplicate")
        bindings = {}
        for binding in row["tool_bindings"]:
            check_cancelled(cancel_event)
            identity = _id(binding["tool_id"])
            if identity in bindings:
                _fail("duplicate")
            bindings[identity] = binding
            distinct_tools.add(identity)
            binding_count += 1
            if binding_count > 1000 or len(distinct_tools) > 500:
                _fail("limit")
            if row["transport"] == "rest":
                operation_ids = set()
                for operation in binding["operations"]:
                    _operation(operation, cancel_event)
                    identity = operation["operation_id"]
                    if identity in operation_ids:
                        _fail("duplicate")
                    operation_ids.add(identity)
            operation_count += len(binding["operations"])
            if operation_count > 2000:
                _fail("limit")
        definitions[key] = (row, bindings)
    return definitions


def _prepare(
    *, raw_payload, raw_manifest, raw_registry, schema, expected_environment_id, cancel_event
):
    """Call-local indexes only; original owners retain whole-document admission."""
    _id(expected_environment_id, "originals")
    profile, _ = _json(raw_payload, cancel_event)
    manifest, _ = _json(raw_manifest, cancel_event)
    if (
        type(profile) is not dict
        or type(profile.get("spec")) is not dict
        or type(manifest) is not dict
        or type(manifest.get("artifacts")) is not list
        or "policy_bundle_digest" not in profile["spec"]
        or type(schema) is not dict
        or type(schema.get("$defs")) is not dict
    ):
        _fail("originals")
    # The carrier owner assumes these fields were admitted by the original owner.
    # Check that structural precondition without replacing its correspondence checks.
    for artifact in manifest["artifacts"]:
        check_cancelled(cancel_event)
        if type(artifact) is not dict or any(
            name not in artifact
            for name in (
                "catalog_id",
                "digest",
                "kind",
                "origin",
                "digest_kind",
                "transport",
                "artifact_id",
            )
        ):
            _fail("originals")
    check_cancelled(cancel_event)
    # Keep this owner's original errors; do not replace its registry/content algorithm.
    registry, carrier, registry_sha, content_sha = _registry_correspondence(
        profile=profile, manifest=manifest, raw_registry=raw_registry, schema=schema
    )
    check_cancelled(cancel_event)
    _walk(registry, cancel_event)
    spec = profile["spec"]
    integrations = _index(
        _rows(spec.get("integration_profiles"), 30),
        "profile_id",
        "IntegrationProfile",
        schema,
        cancel_event,
    )
    services = _index(
        _rows(spec.get("services"), 100), "binding_id", "ServiceBinding", schema, cancel_event
    )
    artifacts = _index(
        _rows(manifest["artifacts"], 200), "artifact_id", "ReleaseArtifact", schema, cancel_event
    )
    authentication = _index(
        registry["authentication_profiles"],
        "profile_id",
        "ProviderAuthenticationProfile",
        schema,
        cancel_event,
    )
    tools = _index(registry["tools"], "tool_id", "ToolDefinition", schema, cancel_event)
    names = set()
    for tool in tools.values():
        check_cancelled(cancel_event)
        key = tool["server_id"], tool["name"]
        if key in names:
            _fail("duplicate")
        names.add(key)
    policies = _index(registry["policies"], "policy_id", "PolicyProfile", schema, cancel_event)
    actions = _index(registry["actions"], "template_id", "ActionTemplate", schema, cancel_event)
    definitions = _catalog(registry["native_protocols"], schema, cancel_event)
    native = {}
    connections = set()
    membership_count = 0
    for identity, row in integrations.items():
        check_cancelled(cancel_event)
        connection = _id(row["connection_id"])
        if connection in connections:
            _fail("selection")
        connections.add(connection)
        if row["transport"] in {"rest", "smtp"}:
            native[identity] = row
            membership_count += len(row["tool_definition_ids"])
    if membership_count > 3000:
        _fail("limit")
    return {
        "native": native,
        "services": services,
        "authentication": authentication,
        "tools": tools,
        "policies": policies,
        "actions": actions,
        "definitions": definitions,
        "artifacts": artifacts,
        "carrier_id": carrier["artifact_id"],
        "payload_sha": _sha(raw_payload),
        "manifest_sha": _sha(raw_manifest),
        "registry_sha": registry_sha,
        "content_sha": content_sha,
        "environment_id": expected_environment_id,
    }


def _origin(endpoint, allowed_ports):
    match = re.fullmatch(r"https://(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9.-]+):([1-9][0-9]{0,4})", endpoint)
    if match is None:
        _fail("origin")
    host, raw_port = match.groups()
    port = int(raw_port)
    if not 1 <= port <= 65535 or port not in allowed_ports:
        _fail("origin")
    if host.startswith("["):
        try:
            ipaddress.IPv6Address(host[1:-1])
        except ipaddress.AddressValueError:
            _fail("origin")
    elif "." in host and all(char in "0123456789." for char in host):
        parts = host.split(".")
        if len(parts) != 4 or any(
            not part or len(part) > 3 or (len(part) > 1 and part[0] == "0") or int(part) > 255
            for part in parts
        ):
            _fail("origin")
    elif len(host) > 253 or any(_DNS_LABEL.fullmatch(part) is None for part in host.split(".")):
        _fail("origin")
    return _row_sha({"transport": "rest", "endpoint": endpoint})


def _artifact(prepared, edges, owner_kind, owner_id, field_name, artifact_id, digest):
    artifact = prepared["artifacts"].get(artifact_id)
    if artifact is None or artifact["digest"] != digest:
        _fail("artifact")
    if field_name == "implementation":
        if any(
            artifact[name] != value
            for name, value in (
                ("kind", "image"),
                ("origin", "first_party"),
                ("transport", "oci"),
                ("digest_kind", "oci_manifest"),
            )
        ):
            _fail("artifact")
    elif field_name in {"input_schema", "output_schema"} and (
        artifact["kind"] != "schema" or artifact["digest_kind"] != "blob"
    ):
        _fail("artifact")
    if field_name in {"implementation", "model_metadata"} and artifact_id == prepared["carrier_id"]:
        _fail("artifact")
    edges.add(
        _NativeArtifactReference(
            owner_kind,
            owner_id,
            field_name,
            artifact_id,
            digest,
            artifact["kind"],
            artifact["digest_kind"],
        )
    )
    if len(edges) > 1600:
        _fail("limit")


def _tool(prepared, row, binding, edges, cancel_event):
    check_cancelled(cancel_event)
    tool = prepared["tools"].get(binding["tool_id"])
    if (
        tool is None
        or tool["kind"] != "domain"
        or tool["effect_class"] not in {"passive_read", "active_read", "effect"}
    ):
        _fail("tool")
    tool_sha = _row_sha(tool)
    if tool_sha != binding["tool_definition_sha256"]:
        _fail("tool")
    if binding["execution_route_id"] != tool["execution_route_id"]:
        _fail("route")
    policy = prepared["policies"].get(tool["authorization_policy_id"])
    if policy is None or _row_sha(policy) != binding["authorization_policy_sha256"]:
        _fail("policy")
    action = None
    if tool["effect_class"] == "passive_read":
        if tool["action_template_id"] is not None or any(
            binding[key] is not None
            for key in ("action_template_sha256", "action_target_type", "executor_id")
        ):
            _fail("action")
    else:
        action_id = tool["action_template_id"]
        if (
            action_id in policy["prohibited_action_ids"]
            or action_id not in policy["allowed_action_template_ids"]
        ):
            _fail("policy")
        action = prepared["actions"].get(action_id)
        permitted = (
            {"sensitive_read", "active_read", "active_diagnostic"}
            if tool["effect_class"] == "active_read"
            else {"mutation", "access_change", "destructive", "publication"}
        )
        if (
            action is None
            or _row_sha(action) != binding["action_template_sha256"]
            or action["effect_class"] not in permitted
            or action["approval_requirement"] == "prohibited"
            or binding["action_target_type"] not in action["allowed_target_types"]
            or binding["executor_id"] != action["executor_id"]
        ):
            _fail("action")
        if (
            action_id in policy["human_gated_action_ids"]
            and action["approval_requirement"] != "human_gated"
        ):
            _fail("policy")
        if row["writer_route_id"] != tool["execution_route_id"]:
            _fail("route")
    for field_name in ("input_schema", "output_schema", "model_metadata"):
        check_cancelled(cancel_event)
        _artifact(
            prepared,
            edges,
            "tool",
            tool["tool_id"],
            field_name,
            tool[field_name + "_artifact_id"],
            tool[field_name + "_digest"],
        )
    return _NativeToolReference(
        tool["tool_id"],
        tool_sha,
        tool["effect_class"],
        tool["execution_route_id"],
        policy["policy_id"],
        _row_sha(policy),
        tool["action_template_id"],
        _row_sha(action) if action is not None else None,
        binding["action_target_type"],
        binding["executor_id"],
        action["effect_class"] if action else None,
        action["approval_requirement"] if action else None,
        action["remote_idempotency"] if action else None,
        _row_sha(binding["operations"]),
        len(binding["operations"]),
    )


def _evaluate(prepared, row, request, request_sha, edges, cancel_event):
    check_cancelled(cancel_event)
    service, authentication = _integration_binding_authentication(
        integration=row, bindings=prepared["services"], authentication=prepared["authentication"]
    )
    identity = row["identity_binding"]
    expected = {
        "environment_id": prepared["environment_id"],
        "integration_profile_id": row["profile_id"],
        "destination_binding_id": row["binding_id"],
        "authentication_profile_id": row["authentication_profile_id"],
        "auth_profile": row["auth_profile"],
        "target": authentication["target"],
        "identity_id": identity["identity_id"] if identity is not None else None,
    }
    if any(request[name] != value for name, value in expected.items()):
        _fail("request_binding")
    key = (
        authentication["target"]["kind"],
        authentication["target"]["definition_id"],
        row["transport"],
        row["protocol_revision"],
    )
    selected = prepared["definitions"].get(key)
    if selected is None:
        _fail("definition")
    definition, bindings = selected
    if (
        not definition["enabled"]
        or row["auth_profile"] not in definition["auth_profiles"]
        or service["kind"] not in definition["service_kinds"]
    ):
        _fail("definition")
    if (
        definition["purpose"] == "agent_tools"
        and row["transport"] == "rest"
        and service["kind"] in {"jira", "confluence"}
    ):
        _fail("definition")
    implementation = definition["implementation"]
    _artifact(
        prepared,
        edges,
        "definition",
        _row_sha(list(key)),
        "implementation",
        implementation["artifact_id"],
        implementation["digest"],
    )
    tools = []
    for tool_id in sorted(row["tool_definition_ids"]):
        check_cancelled(cancel_event)
        if tool_id not in bindings:
            _fail("tool")
        tools.append(_tool(prepared, row, bindings[tool_id], edges, cancel_event))
    passive = {
        prepared["tools"][tool.tool_id]["name"]
        for tool in tools
        if tool.tool_effect_class == "passive_read"
    }
    allowed = row["allowed_read_tools"]
    if len(allowed) != len(set(allowed)) or set(allowed) != passive:
        _fail("tool")
    smtp_reference = None
    if row["transport"] == "rest":
        destination_sha = _origin(
            service["endpoint"], definition["protocol_policy"]["allowed_ports"]
        )
    else:
        if (
            len(tools) != 1
            or tools[0].tool_effect_class != "effect"
            or tools[0].action_template_id != "native.smtp.send.v1"
            or tools[0].approval_requirement != "human_gated"
            or tools[0].remote_idempotency != "reconcile_only"
        ):
            _fail("smtp")
        smtp = request["smtp_profile"]
        policy = definition["protocol_policy"]
        if (
            smtp is None
            or type(smtp["port"]) is not int
            or {"port": smtp["port"], "tls_mode": smtp["tls_mode"]} not in policy["port_tls_pairs"]
            or smtp["minimum_tls"] != policy["minimum_tls"]
        ):
            _fail("smtp")
        smtp_reference = _NativeSmtpProfileReference(
            smtp["profile_id"], smtp["revision"], _row_sha(smtp)
        )
        destination_sha = _row_sha(
            {
                "transport": "smtp",
                **{
                    name: smtp[name]
                    for name in (
                        "host",
                        "port",
                        "tls_mode",
                        "minimum_tls",
                        "trust_profile_id",
                        "destination_policy_id",
                    )
                },
            }
        )
    result = _NativeProfileReference(
        row["profile_id"],
        row["transport"],
        definition["purpose"],
        key[0],
        key[1],
        key[3],
        _row_sha(definition),
        row["binding_id"],
        _row_sha(service),
        row["authentication_profile_id"],
        _row_sha(authentication),
        row["connection_id"],
        request_sha,
        request["application_project_id"],
        request["environment_id"],
        (identity["identity_id"], identity["generation"], identity["intent_digest"])
        if identity
        else None,
        destination_sha,
        smtp_reference,
        tuple(tools),
    )
    if len(canonical_json(asdict(result))) > _DOCUMENT_BYTES:
        _fail("limit")
    check_cancelled(cancel_event)
    return result


def _encode_correspondence(result):
    try:
        encoded = canonical_json({"version": 1, **asdict(result)})
    except (ValueError, TypeError, RecursionError, UnicodeError):
        _fail("result")
    if len(encoded) > _TOTAL_BYTES:
        _fail("limit")
    return encoded


def _selected(prepared, selected_ids, requests, selection, schema, cancel_event):
    # The entire selected digest barrier precedes the first new JSON parse.
    for identity in selected_ids:
        check_cancelled(cancel_event)
        row = prepared["native"][identity]
        if requests[row["connection_id"]].request_sha256 != row["native_connection_request_sha256"]:
            _fail("request_digest")
    nodes = 0
    profiles = []
    edges = set()
    for identity in selected_ids:
        check_cancelled(cancel_event)
        row = prepared["native"][identity]
        captured = requests[row["connection_id"]]
        request, count = _json(captured.request_bytes, cancel_event)
        nodes += count
        if nodes > _NODES:
            _fail("request_limit")
        _validate("ConnectionCreate", request, schema, cancel_event)
        try:
            _validate_smtp_configuration(request)
        except ValueError:
            _fail("smtp")
        profiles.append(
            _evaluate(prepared, row, request, captured.request_sha256, edges, cancel_event)
        )
    result = _NativeProtocolReferences(
        selection,
        prepared["payload_sha"],
        prepared["manifest_sha"],
        prepared["registry_sha"],
        prepared["content_sha"],
        prepared["carrier_id"],
        tuple(profiles),
        tuple(
            sorted(
                edges,
                key=lambda edge: (
                    edge.owner_kind,
                    edge.owner_id,
                    edge.field,
                    edge.artifact_id,
                    edge.artifact_sha256,
                    edge.artifact_kind,
                    edge.digest_kind,
                ),
            )
        ),
        tuple(sorted(set(prepared["native"]) - set(selected_ids))),
        tuple(selected_ids),
    )
    _encode_correspondence(result)
    check_cancelled(cancel_event)
    return result


def _check_native_protocol_all(
    *,
    requests: _NativeConnectionRequests,
    raw_payload: bytes,
    raw_manifest: bytes,
    raw_registry: bytes,
    schema: dict,
    expected_environment_id: str,
    cancel_event: Event,
) -> _NativeProtocolReferences:
    captured = _requests(requests, cancel_event)
    prepared = _prepare(
        raw_payload=raw_payload,
        raw_manifest=raw_manifest,
        raw_registry=raw_registry,
        schema=schema,
        expected_environment_id=expected_environment_id,
        cancel_event=cancel_event,
    )
    if set(captured) != {row["connection_id"] for row in prepared["native"].values()}:
        _fail("selection")
    return _selected(
        prepared, tuple(sorted(prepared["native"])), captured, "all_native", schema, cancel_event
    )


def _check_native_protocol_one(
    *,
    integration_profile_id: str,
    connection_id: str,
    raw_connection_request: bytes,
    raw_payload: bytes,
    raw_manifest: bytes,
    raw_registry: bytes,
    schema: dict,
    expected_environment_id: str,
    cancel_event: Event,
) -> _NativeProtocolReferences:
    check_cancelled(cancel_event)
    _id(integration_profile_id, "selection")
    _id(connection_id, "request_key")
    snapshot = _snapshot_native_connection_requests(
        raw_native_connection_requests_by_connection_id={connection_id: raw_connection_request},
        cancel_event=cancel_event,
    )
    captured = _requests(snapshot, cancel_event)
    prepared = _prepare(
        raw_payload=raw_payload,
        raw_manifest=raw_manifest,
        raw_registry=raw_registry,
        schema=schema,
        expected_environment_id=expected_environment_id,
        cancel_event=cancel_event,
    )
    row = prepared["native"].get(integration_profile_id)
    if row is None or row["connection_id"] != connection_id:
        _fail("selection")
    return _selected(
        prepared, (integration_profile_id,), captured, "one_native", schema, cancel_event
    )
