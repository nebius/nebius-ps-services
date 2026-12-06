"""Compile two supplied private source documents, without granting authority."""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass

import yaml
from jsonschema import Draft202012Validator, FormatChecker, ValidationError, validators

from ai_support.configuration import agent_configuration_profile_policy
from ai_support.configuration_artifacts import _schemas
from ai_support.contracts import canonical_json

_APPLICATION_BYTES = 1024 * 1024
_RELEASE_BYTES = 16 * 1024
_MAX_EVENTS = 100_000
_MAX_DEPTH = 32
_NUMBER = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?\Z")
_SHA256 = re.compile(r"[a-f0-9]{64}\Z")
_SourceValidator = validators.extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine(
        "integer", lambda checker, value: type(value) is int
    ),
)


class _SourceLoader(yaml.BaseLoader):
    # BaseLoader does not apply SafeLoader's YAML-specific scalar resolvers.
    # Reject at the scanner: the parser silently consumes reserved directives.
    def scan_directive(self):
        raise ValueError("configuration_source_yaml")


@dataclass(frozen=True, slots=True, repr=False)
class CompiledConfigurationSource:
    """Private immutable content observations, not verified configuration."""

    payload_bytes: bytes
    payload_sha256: str
    release_manifest_digest: str
    application_source_sha256: str
    release_source_sha256: str
    schema_sha256: str
    payload_schema_sha256: str
    qualified_for_runtime: bool = False


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _inputs(files, raw_manifest, expected):
    if type(files) is not tuple or len(files) != 2:
        raise ValueError("configuration_source_files")
    supplied = {}
    limits = {"application.yaml": _APPLICATION_BYTES, "release.yaml": _RELEASE_BYTES}
    for pair in files:
        if (
            type(pair) is not tuple
            or len(pair) != 2
            or type(pair[0]) is not str
            or pair[0] not in limits
            or pair[0] in supplied
        ):
            raise ValueError("configuration_source_files")
        name, raw = pair
        if type(raw) is not bytes or len(raw) > limits[name]:
            raise ValueError("configuration_source_bytes")
        supplied[name] = raw
    if type(raw_manifest) is not bytes or not 0 < len(raw_manifest) <= _APPLICATION_BYTES:
        raise ValueError("configuration_source_bytes")
    if any(type(value) is not str or not 0 < len(value) <= 512 for value in expected):
        raise ValueError("configuration_source_scope")
    return supplied


def _preflight(texts):
    count = 0
    for text in texts:
        depth = documents = 0
        for event in yaml.parse(text, Loader=_SourceLoader):
            count += 1
            if count > _MAX_EVENTS:
                raise ValueError("configuration_source_yaml_limit")
            if (
                isinstance(event, yaml.AliasEvent)
                or getattr(event, "anchor", None) is not None
                or getattr(event, "tag", None) is not None
            ):
                raise ValueError("configuration_source_yaml")
            if isinstance(event, yaml.DocumentStartEvent):
                documents += 1
                if documents != 1 or event.version is not None or event.tags is not None:
                    raise ValueError("configuration_source_yaml")
            if isinstance(event, (yaml.MappingStartEvent, yaml.SequenceStartEvent)):
                depth += 1
                if depth > _MAX_DEPTH:
                    raise ValueError("configuration_source_yaml_limit")
                if depth == 1 and not isinstance(event, yaml.MappingStartEvent):
                    raise ValueError("configuration_source_yaml")
            elif isinstance(event, (yaml.MappingEndEvent, yaml.SequenceEndEvent)):
                depth -= 1
            elif isinstance(event, yaml.ScalarEvent) and (
                depth == 0 or event.style is None and event.value == ""
            ):
                raise ValueError("configuration_source_yaml")
        if documents != 1:
            raise ValueError("configuration_source_yaml")


def _scalar(node):
    value = node.value
    if node.style is not None:
        return value
    if value == "":
        raise ValueError("configuration_source_yaml")
    if value in ("true", "false", "null"):
        return {"true": True, "false": False, "null": None}[value]
    if _NUMBER.fullmatch(value):
        number = json.loads(value)
        if type(number) is int and abs(number) > 2**53 - 1:
            raise ValueError("configuration_source_yaml")
        if type(number) is float and not math.isfinite(number):
            raise ValueError("configuration_source_yaml")
        return number
    return value


def _value(node):
    if isinstance(node, yaml.ScalarNode):
        return _scalar(node)
    if isinstance(node, yaml.SequenceNode):
        return [_value(child) for child in node.value]
    if isinstance(node, yaml.MappingNode):
        result = {}
        for key_node, child in node.value:
            if not isinstance(key_node, yaml.ScalarNode):
                raise ValueError("configuration_source_yaml")
            key = _scalar(key_node)
            if type(key) is not str or key == "<<" or key in result:
                raise ValueError("configuration_source_yaml")
            result[key] = _value(child)
        return result
    raise ValueError("configuration_source_yaml")


def _documents(supplied):
    try:
        texts = []
        for name in ("application.yaml", "release.yaml"):
            raw = supplied[name]
            if raw.startswith(b"\xef\xbb\xbf"):
                raise ValueError("configuration_source_yaml")
            texts.append(raw.decode("utf-8", errors="strict"))
        # Both streams are bounded before either complete node graph is built.
        _preflight(texts)
        documents = tuple(_value(yaml.compose(text, Loader=_SourceLoader)) for text in texts)
        # Reject invalid Unicode scalar values even in unknown schema properties.
        for value in documents:
            canonical_json(value)
        return documents
    except (yaml.YAMLError, UnicodeError, TypeError, OverflowError, RecursionError):
        raise ValueError("configuration_source_yaml") from None
    except ValueError as error:
        if str(error) in {"configuration_source_yaml", "configuration_source_yaml_limit"}:
            raise
        raise ValueError("configuration_source_yaml") from None


def compile_configuration_source(
    *,
    files: tuple[tuple[str, bytes], ...],
    raw_manifest: bytes,
    expected_repository_binding_id: str,
    expected_environment_id: str,
    expected_deployment_id: str,
) -> CompiledConfigurationSource:
    """Transform exact supplied sources using installed schemas; perform no retrieval.

    The caller owns complete-tree selection and regular-file provenance. Manifest
    digest equality authenticates nothing. Git, signing, reference closure and
    authorizing-binding immutability remain with their existing owners.
    """
    supplied = _inputs(
        files,
        raw_manifest,
        (expected_repository_binding_id, expected_environment_id, expected_deployment_id),
    )
    payload, release = _documents(supplied)
    manifest_digest = _digest(raw_manifest)
    if (
        set(release) != {"release_manifest_digest"}
        or type(release["release_manifest_digest"]) is not str
        or not _SHA256.fullmatch(release["release_manifest_digest"])
        or release["release_manifest_digest"] != manifest_digest
    ):
        raise ValueError("configuration_source_release")
    try:
        domain_schema, schema, schema_bytes = _schemas()
        _SourceValidator(schema, format_checker=FormatChecker()).validate(payload)
        agent_configuration_profile_policy(payload, schema=domain_schema)
        content = canonical_json(payload)
    except (OSError, ValueError, TypeError, RecursionError, UnicodeError, ValidationError):
        raise ValueError("configuration_source_schema") from None
    bindings = payload["spec"]["configuration_repositories"]
    identities = [row["binding_id"] for row in bindings]
    if (
        len(identities) != len(set(identities))
        or sum(
            row["binding_id"] == expected_repository_binding_id
            and row["environment_id"] == expected_environment_id
            for row in bindings
        )
        != 1
        or payload["metadata"]["name"] != expected_deployment_id
    ):
        raise ValueError("configuration_source_scope")
    if len(content) > _APPLICATION_BYTES:
        raise ValueError("configuration_source_bytes")
    return CompiledConfigurationSource(
        payload_bytes=content,
        payload_sha256=_digest(content),
        release_manifest_digest=manifest_digest,
        application_source_sha256=_digest(supplied["application.yaml"]),
        release_source_sha256=_digest(supplied["release.yaml"]),
        schema_sha256=_digest(schema_bytes),
        payload_schema_sha256=_digest(canonical_json(schema)),
    )
