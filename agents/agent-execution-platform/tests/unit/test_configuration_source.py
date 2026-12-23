"""Two-file source compilation is content transformation, never authority."""

import copy
import dataclasses
import hashlib
import json
import threading
from pathlib import Path

import pytest
import yaml

from ai_support.contracts import DATA, canonical_json, strict_json

ROOT = Path(__file__).resolve().parents[2]
RESOURCE_CASES = json.loads((ROOT / "docs/contracts/fixtures/resources.json").read_text())["cases"]


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


@pytest.mark.parametrize(
    "case",
    [
        case
        for case in RESOURCE_CASES
        if case["name"]
        in {
            "explicit-below-100MiB",
            "exact-response-reserve",
            "one-byte-response-deficit",
            "fractional-clipped-stop-equality",
            "fractional-small-boundaries",
            "rounded-boundary-collapse",
            "safe-integer-intermediates",
        }
    ],
    ids=lambda case: case["name"],
)
def test_current_resource_arithmetic_uses_original_source_owner(source_inputs, case):
    owner, arguments, payload = source_inputs
    policy = next(change["value"] for change in case["mutations"] if change["path"] == ["policy"])
    payload["spec"]["resource_management"] = copy.deepcopy(policy)
    replace(arguments, "application.yaml", canonical_json(payload))
    before = copy.deepcopy(arguments)
    if case["expected_codes"]:
        with pytest.raises(ValueError, match="^configuration_source_schema$"):
            owner.compile_configuration_source(**arguments)
    else:
        result = owner.compile_configuration_source(**arguments)
        assert strict_json(result.payload_bytes)["spec"]["resource_management"] == policy
        assert result.schema_sha256 == digest((DATA / "schemas/domain.schema.json").read_bytes())
        assert result.qualified_for_runtime is False
    assert arguments == before


@pytest.mark.parametrize("selected", [True, False])
def test_resource_recovery_reference_refuses_original_source_owner(source_inputs, selected):
    owner, arguments, payload = source_inputs
    profiles = payload["spec"]["resource_management"]["workload_profiles"]
    profiles[0 if selected else 1]["recovery"]["metric_rules"][0]["signal_slot"] = "foreign"
    replace(arguments, "application.yaml", canonical_json(payload))
    with pytest.raises(ValueError, match="^configuration_source_schema$"):
        owner.compile_configuration_source(**arguments)


@pytest.fixture
def source_inputs():
    from ai_support import configuration_source

    fixtures = json.loads((ROOT / "docs/contracts/fixtures/domain.json").read_text())
    payload = next(
        row["value"] for row in fixtures["fixtures"] if row["name"] == "DeploymentProfile-valid"
    )
    for field in ("configuration_digest", "release_manifest_digest"):
        del payload["spec"][field]
    binding = payload["spec"]["configuration_repositories"][0]
    manifest = b'{"supplied":"original unauthenticated bytes"}'
    arguments = {
        "files": (
            ("application.yaml", yaml.safe_dump(payload, sort_keys=False).encode()),
            ("release.yaml", f"release_manifest_digest: {digest(manifest)}\n".encode()),
        ),
        "raw_manifest": manifest,
        "expected_repository_binding_id": binding["binding_id"],
        "expected_environment_id": binding["environment_id"],
        "expected_deployment_id": payload["metadata"]["name"],
    }
    return configuration_source, arguments, payload


def replace(arguments, name, content):
    arguments["files"] = tuple(
        (key, content if key == name else raw) for key, raw in arguments["files"]
    )


def test_actual_bytes_are_canonical_private_and_unqualified(source_inputs):
    owner, arguments, payload = source_inputs
    before = copy.deepcopy(arguments)
    result = owner.compile_configuration_source(**arguments)
    assert arguments == before
    assert result.payload_bytes == canonical_json(payload)
    assert result.payload_sha256 == digest(result.payload_bytes)
    assert result.release_manifest_digest == digest(arguments["raw_manifest"])
    assert result.application_source_sha256 == digest(arguments["files"][0][1])
    assert result.release_source_sha256 == digest(arguments["files"][1][1])
    assert result.schema_sha256 == digest((DATA / "schemas/domain.schema.json").read_bytes())
    assert len(result.payload_schema_sha256) == 64
    assert result.qualified_for_runtime is False
    assert payload["metadata"]["name"] not in repr(result)
    assert result.payload_bytes.decode() not in repr(result)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.payload_bytes = b"{}"
    assert not hasattr(result, "review_approved")


def test_presentation_and_file_order_preserve_payload_not_raw_source_hashes(source_inputs):
    owner, arguments, payload = source_inputs
    first = owner.compile_configuration_source(**arguments)
    replace(
        arguments,
        "application.yaml",
        b"---\n# different presentation\n" + canonical_json(payload) + b"\n...\n",
    )
    replace(
        arguments,
        "release.yaml",
        b"# selection\n"
        + canonical_json({"release_manifest_digest": digest(arguments["raw_manifest"])}),
    )
    arguments["files"] = tuple(reversed(arguments["files"]))
    second = owner.compile_configuration_source(**arguments)
    assert second.payload_bytes == first.payload_bytes
    assert second.payload_sha256 == first.payload_sha256
    assert second.application_source_sha256 != first.application_source_sha256
    assert second.release_source_sha256 != first.release_source_sha256


@pytest.mark.parametrize(
    "files",
    [
        (),
        [],
        (("application.yaml", b"{}"),),
        (("application.yaml", b"{}"), ("application.yaml", b"{}")),
        (("../application.yaml", b"{}"), ("release.yaml", b"{}")),
        (("./application.yaml", b"{}"), ("release.yaml", b"{}")),
        (("application.yaml", b"{}"), ("release.yaml", b"{}"), ("policies.yaml", b"{}")),
        (["application.yaml", b"{}"], ("release.yaml", b"{}")),
        (("application.yaml", bytearray(b"{}")), ("release.yaml", b"{}")),
    ],
)
def test_exact_immutable_file_set_before_parsing(source_inputs, files, monkeypatch):
    owner, arguments, _ = source_inputs
    arguments["files"] = files
    monkeypatch.setattr(owner.yaml, "parse", lambda *a, **k: pytest.fail("parser called"))
    with pytest.raises(ValueError, match="^configuration_source_(files|bytes)$"):
        owner.compile_configuration_source(**arguments)


@pytest.mark.parametrize(
    "field", ["expected_repository_binding_id", "expected_environment_id", "expected_deployment_id"]
)
@pytest.mark.parametrize("value", ["", "x" * 513, 1, "wrong"])
def test_independent_scope_cannot_be_inferred(source_inputs, field, value):
    owner, arguments, _ = source_inputs
    arguments[field] = value
    with pytest.raises(ValueError, match="^configuration_source_scope$"):
        owner.compile_configuration_source(**arguments)


@pytest.mark.parametrize(
    "case",
    [
        "duplicate_binding",
        "wrong_binding_environment",
        "deployment",
        "configuration_digest",
        "release_manifest_digest",
        "unknown_field",
        "distributed_order",
        "boolean_integer",
        "fractional_integer",
        "exponent_integer",
        "resource_duplicate",
    ],
)
def test_schema_scope_and_existing_policy_failures(source_inputs, case):
    owner, arguments, payload = source_inputs
    spec = payload["spec"]
    if case == "duplicate_binding":
        row = copy.deepcopy(spec["configuration_repositories"][0])
        row["target_branch"] += "-other"
        spec["configuration_repositories"].append(row)
    elif case == "wrong_binding_environment":
        spec["configuration_repositories"][0]["environment_id"] = "wrong"
    elif case == "deployment":
        payload["metadata"]["name"] = "wrong"
    elif case in {"configuration_digest", "release_manifest_digest"}:
        spec[case] = "0" * 64
    elif case == "unknown_field":
        spec["unapproved_private_material"] = "must-not-appear"
    elif case == "distributed_order":
        spec["distributed_execution"]["max_pending_runs_per_project"] = (
            spec["distributed_execution"]["max_pending_runs_per_tenant"] + 1
        )
    elif case in {"boolean_integer", "fractional_integer", "exponent_integer"}:
        spec["capacity"]["max_active_cases"] = True if case == "boolean_integer" else 1.0
    else:
        spec["resource_management"]["workload_profiles"].append(
            copy.deepcopy(spec["resource_management"]["workload_profiles"][0])
        )
    raw = yaml.safe_dump(payload).encode()
    if case == "exponent_integer":
        raw = raw.replace(b"max_active_cases: 1.0", b"max_active_cases: 1e0")
    replace(arguments, "application.yaml", raw)
    with pytest.raises(ValueError, match="^configuration_source_(schema|scope)$") as failure:
        owner.compile_configuration_source(**arguments)
    assert "must-not-appear" not in str(failure.value)


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"null",
        b"[]",
        b"\xff",
        b"\xef\xbb\xbf{}",
        b"---\n{}\n---\n{}",
        b"%YAML 1.1\n---\n{}",
        b"%YAML 1.2\n---\n{}",
        b"%TAG !e! tag:example.invalid,2026:\n---\n{}",
        b"%RESERVED ignored-value\n---\n{}",
        b"x: !!str private-marker",
        b"!private {}",
        b"x: &unused private-marker",
        b"x: &anchor private-marker\ny: *anchor",
        b"x:",
        b"<<: {}",
        b"'<<': {}",
        b"x: 1\nx: 2",
        b'x: 1\n"\\x78": 2',
        b"x: {nested: 1, nested: 2}",
        b"1: value",
        b"true: value",
        b"null: value",
        b"? [x, y]\n: z",
        b"x: 1e9999",
        b"x: 9007199254740992",
        b'x: "\\uD800"',
    ],
)
def test_yaml_rejections_are_static_and_precede_schema(source_inputs, raw, monkeypatch):
    owner, arguments, _ = source_inputs
    replace(arguments, "application.yaml", raw)
    with pytest.raises(ValueError, match="^configuration_source_yaml$") as failure:
        owner.compile_configuration_source(**arguments)
    assert "private-marker" not in str(failure.value)


@pytest.mark.parametrize(
    "token,expected",
    [
        ("yes", "yes"),
        ("on", "on"),
        ("TRUE", "TRUE"),
        ("~", "~"),
        ("012", "012"),
        ("0x10", "0x10"),
        ("1_000", "1_000"),
        ("2026-12-04", "2026-12-04"),
        (".nan", ".nan"),
        (".inf", ".inf"),
        ('"true"', "true"),
        ("'123'", "123"),
        ("|\n    multi\n    line", "multi\nline\n"),
        (">\n    multi\n    line", "multi line\n"),
    ],
)
def test_non_json_plain_and_quoted_values_stay_strings(source_inputs, token, expected):
    owner, arguments, payload = source_inputs
    raw = yaml.safe_dump(payload, sort_keys=False).encode()
    owner_value = payload["metadata"]["owner"].encode()
    raw = raw.replace(b"owner: " + owner_value, b"owner: " + token.encode())
    replace(arguments, "application.yaml", raw)
    assert (
        strict_json(owner.compile_configuration_source(**arguments).payload_bytes)["metadata"][
            "owner"
        ]
        == expected
    )


@pytest.mark.parametrize("value", ["true", "false", "null", "123", "1.5", "1e0", "''"])
def test_scalar_type_and_empty_strings_are_not_coerced_to_required_strings(source_inputs, value):
    owner, arguments, payload = source_inputs
    raw = (
        yaml.safe_dump(payload)
        .encode()
        .replace(b"owner: " + payload["metadata"]["owner"].encode(), b"owner: " + value.encode())
    )
    replace(arguments, "application.yaml", raw)
    with pytest.raises(ValueError, match="^configuration_source_schema$"):
        owner.compile_configuration_source(**arguments)


@pytest.mark.parametrize(
    "raw",
    [
        b"{}",
        b"release_manifest_digest: false",
        b"release_manifest_digest: " + b"a" * 63,
        b"release_manifest_digest: " + b"A" * 64,
        b"release_manifest_digest: " + b"0" * 64,
    ],
)
def test_release_selection_is_closed_and_matches_original_bytes(source_inputs, raw):
    owner, arguments, _ = source_inputs
    replace(arguments, "release.yaml", raw)
    with pytest.raises(ValueError, match="^configuration_source_release$"):
        owner.compile_configuration_source(**arguments)


def test_extra_release_properties_reject(source_inputs):
    owner, arguments, _ = source_inputs
    replace(arguments, "release.yaml", arguments["files"][1][1] + b"trusted: true\n")
    with pytest.raises(ValueError, match="^configuration_source_release$"):
        owner.compile_configuration_source(**arguments)


@pytest.mark.parametrize(
    "field,limit",
    [("application.yaml", 1048576), ("release.yaml", 16384), ("raw_manifest", 1048576)],
)
def test_input_bounds_precede_parser(source_inputs, field, limit, monkeypatch):
    owner, arguments, _ = source_inputs
    if field == "raw_manifest":
        arguments[field] = b"x" * (limit + 1)
    else:
        replace(arguments, field, b"x" * (limit + 1))
    monkeypatch.setattr(owner.yaml, "parse", lambda *a, **k: pytest.fail("parser called"))
    with pytest.raises(ValueError, match="^configuration_source_bytes$"):
        owner.compile_configuration_source(**arguments)


@pytest.mark.parametrize("case", ["depth", "events", "second_file_events", "second_file_directive"])
def test_both_files_preflight_before_any_graph_construction(source_inputs, case, monkeypatch):
    owner, arguments, _ = source_inputs
    if case == "depth":
        replace(arguments, "application.yaml", b"x: " + b"[" * 32 + b"0" + b"]" * 32)
    elif case == "events":
        replace(arguments, "application.yaml", b"x: [" + b"0," * 100001 + b"0]")
    elif case == "second_file_events":
        replace(arguments, "application.yaml", b"x: [" + b"0," * 99985 + b"0]")
        replace(arguments, "release.yaml", b"x: [" + b"0," * 20 + b"0]")
    else:
        replace(arguments, "release.yaml", b"%RESERVED ignored\n---\n{}")
    monkeypatch.setattr(owner.yaml, "compose", lambda *a, **k: pytest.fail("construction started"))
    with pytest.raises(ValueError, match="^configuration_source_yaml(_limit)?$"):
        owner.compile_configuration_source(**arguments)


def test_parser_does_not_change_global_yaml_or_chart_semantics(source_inputs):
    owner, arguments, _ = source_inputs
    from ai_support.release_archives import _chart_metadata

    constructors = dict(yaml.SafeLoader.yaml_constructors)
    resolvers = copy.deepcopy(yaml.SafeLoader.yaml_implicit_resolvers)
    owner.compile_configuration_source(**arguments)
    assert constructors == yaml.SafeLoader.yaml_constructors
    assert resolvers == yaml.SafeLoader.yaml_implicit_resolvers
    assert (
        _chart_metadata(b"name: example\nflag: yes\n", cancel_event=threading.Event())[0]["flag"]
        is True
    )


@pytest.mark.parametrize("name,limit", [("application.yaml", 1048576), ("release.yaml", 16384)])
def test_exact_source_byte_bound_is_allowed(source_inputs, name, limit):
    owner, arguments, payload = source_inputs
    raw = dict(arguments["files"])[name]
    raw += b"#" + b"x" * (limit - len(raw) - 1)
    assert len(raw) == limit
    replace(arguments, name, raw)
    assert owner.compile_configuration_source(**arguments).payload_bytes == canonical_json(payload)


@pytest.mark.parametrize("excess", [0, 1])
def test_actual_canonical_output_byte_bound(source_inputs, excess):
    owner, arguments, payload = source_inputs
    # A structurally allowed inert origin exercises escaping expansion only.
    # It is never used as a network destination or claimed deployment-valid.
    payload["spec"]["public_origin"] = "https://"
    remaining = 1048576 + excess - len(canonical_json(payload))
    payload["spec"]["public_origin"] += '"' * (remaining // 2) + "x" * (remaining % 2)
    expected = canonical_json(payload)
    assert len(expected) == 1048576 + excess
    raw = yaml.safe_dump(payload).encode()
    assert len(raw) < 1048576
    replace(arguments, "application.yaml", raw)
    if excess:
        with pytest.raises(ValueError, match="^configuration_source_bytes$"):
            owner.compile_configuration_source(**arguments)
    else:
        assert owner.compile_configuration_source(**arguments).payload_bytes == expected


@pytest.mark.parametrize("value", [None, bytearray(b"{}"), b""])
def test_manifest_is_concrete_nonempty_bytes_before_yaml(source_inputs, value, monkeypatch):
    owner, arguments, _ = source_inputs
    arguments["raw_manifest"] = value
    monkeypatch.setattr(owner.yaml, "parse", lambda *a, **k: pytest.fail("parser called"))
    with pytest.raises(ValueError, match="^configuration_source_bytes$"):
        owner.compile_configuration_source(**arguments)


def test_mutable_and_subclass_inputs_never_invoke_conversion_hooks(source_inputs):
    owner, arguments, _ = source_inputs

    class UntrustedBytes(bytes):
        def __len__(self):
            pytest.fail("custom byte length invoked")

    replace(arguments, "application.yaml", UntrustedBytes(b"{}"))
    with pytest.raises(ValueError, match="^configuration_source_bytes$"):
        owner.compile_configuration_source(**arguments)


@pytest.mark.parametrize("value", ["99.25", "9.925e1"])
def test_json_fraction_and_exponent_in_number_schema_positions(source_inputs, value):
    owner, arguments, payload = source_inputs
    raw = yaml.safe_dump(payload).encode()
    previous = str(payload["spec"]["objectives"]["availability_percent"]).encode()
    replace(
        arguments,
        "application.yaml",
        raw.replace(
            b"availability_percent: " + previous, b"availability_percent: " + value.encode()
        ),
    )
    observed = strict_json(owner.compile_configuration_source(**arguments).payload_bytes)
    assert observed["spec"]["objectives"]["availability_percent"] == 99.25
