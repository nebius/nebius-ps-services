"""Wheel selection and byte joins; mocked authentication is only a unit seam."""

import copy
import dataclasses
import hashlib
import io
import platform
import threading
import zipfile
from pathlib import Path

import pytest
from tests.fixtures.migration_wheel import DIST, package_files, wheel

from ai_support.contracts import canonical_json
from ai_support.model_gateway import expected_sources as s


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def plan(**changes):
    value = {
        "format": "aep.gateway-expectation-plan.v1",
        "python_version": platform.python_version(),
        "cache_tag": "cpython-312",
        "compile_mode": "exec",
        "dont_inherit": True,
        "optimize": 0,
        "filename_root": "/opt/aep/gateway/python",
        "modules": [
            {"module_name": "ai_support.selected", "member_path": "ai_support/selected.py"}
        ],
        "root_bindings": [{"module_name": "ai_support.selected", "qualified_name": "target"}],
        "trusted_base_sha256": "a" * 64,
    }
    value.update(changes)
    return value


def make_wheel(*, source=b"def target():\n    return 7\n", selection=None, extra=None):
    contents = package_files()
    contents["ai_support/selected.py"] = source
    contents[s.PLAN_MEMBER] = canonical_json(plan() if selection is None else selection)
    contents.update(extra or {})
    return wheel(contents)


def originals(raw):
    return {
        "raw_manifest": canonical_json(
            {
                "artifacts": [
                    {
                        "artifact_id": "wheel:aep-python",
                        "catalog_id": "wheel:aep-python",
                        "kind": "wheel",
                        "digest_kind": "blob",
                        "digest": sha(raw),
                    }
                ]
            }
        ),
        "detached_signature": {},
        "trust_policy": {},
        "public_key_pem": b"unit-only",
        "bundle_bytes": b"unit-only",
        "cosign_executable": Path("/unit/no-tool"),
        "packaging_catalog_bytes": b"unit-only",
        "deployment_catalog_bytes": b"unit-only",
        "configuration_schema_bytes": b"unit-only",
        "wheel_bytes": raw,
        "cancel_event": threading.Event(),
    }


@pytest.fixture
def authentication_seam(monkeypatch):
    calls = []

    def verify(**arguments):
        calls.append(arguments)

    monkeypatch.setattr(s, "verify_release_inventory", verify)
    return calls


def capture(raw):
    return s.capture_expected_sources(**originals(raw))


def test_capture_calls_existing_authentication_and_retains_exact_original_hashes(
    authentication_seam,
):
    raw = make_wheel()
    arguments = originals(raw)
    result = s.capture_expected_sources(**arguments)
    assert len(authentication_seam) == 1
    assert authentication_seam[0] == {k: v for k, v in arguments.items() if k != "wheel_bytes"}
    assert result.manifest_bytes == arguments["raw_manifest"]
    assert result.manifest_sha256 == sha(arguments["raw_manifest"])
    assert result.application_wheel_sha256 == sha(raw)
    assert result.wheel_bytes == raw
    assert result.plan_sha256 == sha(result.plan_bytes)
    assert result.runtime_lock_sha256 == sha(b"version = 1\n")
    assert result.modules[0].source_sha256 == sha(b"def target():\n    return 7\n")
    assert result.root_bindings == (("ai_support.selected", "target"),)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.plan_bytes = b"changed"
    assert not hasattr(result, "authenticated")


def test_failed_authentication_never_inspects_wheel(monkeypatch):
    def refuse(**_):
        raise ValueError("release_binding")

    monkeypatch.setattr(s, "verify_release_inventory", refuse)
    monkeypatch.setattr(
        s, "inspect_migration_wheel", lambda _: pytest.fail("unauthenticated inspection")
    )
    with pytest.raises(ValueError, match="^release_binding$"):
        capture(make_wheel())


@pytest.mark.parametrize(
    "changes",
    [
        {"filename_root": "/observed/path"},
        {"dont_inherit": 1},
        {"optimize": False},
        {"compile_mode": "eval"},
        {"cache_tag": "cpython-313"},
        {"python_version": "3.13.1"},
        {"trusted_base_sha256": "g" * 64},
        {"extra": "rejected"},
        {"modules": []},
        {"modules": [{"module_name": "foreign.selected", "member_path": "ai_support/selected.py"}]},
        {"modules": [{"module_name": "ai_support.other", "member_path": "ai_support/selected.py"}]},
        {"modules": [{"module_name": "ai_support.selected", "member_path": "../selected.py"}]},
        {"modules": plan()["modules"] * 2},
        {"root_bindings": plan()["root_bindings"] * 2},
        {"root_bindings": [{"module_name": "ai_support.other", "qualified_name": "target"}]},
        {"root_bindings": [{"module_name": "ai_support.selected", "qualified_name": "target()"}]},
    ],
)
def test_closed_plan_and_module_root_joins_refuse(authentication_seam, changes):
    with pytest.raises(ValueError, match="^gateway_expected_sources_input$"):
        capture(make_wheel(selection=plan(**changes)))


def test_ambiguous_package_and_module_mapping_refuses(authentication_seam):
    with pytest.raises(ValueError, match="^gateway_expected_sources_input$"):
        capture(make_wheel(extra={"ai_support/selected/__init__.py": b"# ambiguous\n"}))


def test_noncanonical_plan_and_missing_plan_refuse(authentication_seam):
    contents = package_files()
    for change in ({}, {s.PLAN_MEMBER: canonical_json(plan()) + b"\n"}):
        with pytest.raises(ValueError, match="^gateway_expected_sources_input$"):
            capture(wheel({**contents, **change}))


@pytest.mark.parametrize("mutation", ["digest", "kind", "digest_kind", "missing", "duplicate"])
def test_wheel_selection_is_unique_and_exact(authentication_seam, mutation):
    arguments = originals(make_wheel())
    value = {
        "artifacts": [
            {
                "artifact_id": "wheel:aep-python",
                "catalog_id": "wheel:aep-python",
                "kind": "wheel",
                "digest_kind": "blob",
                "digest": sha(arguments["wheel_bytes"]),
            }
        ]
    }
    if mutation == "duplicate":
        value["artifacts"] *= 2
    elif mutation == "missing":
        value["artifacts"] = []
    else:
        value["artifacts"][0][mutation] = "wrong"
    arguments["raw_manifest"] = canonical_json(value)
    with pytest.raises(ValueError, match="^gateway_expected_sources_input$"):
        s.capture_expected_sources(**arguments)


def rewrite_archive(raw, name, replacement):
    output = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as source, zipfile.ZipFile(output, "w") as target:
        for entry in source.infolist():
            target.writestr(entry, replacement if entry.filename == name else source.read(entry))
    return output.getvalue()


@pytest.mark.parametrize(
    "member", [s.PLAN_MEMBER, s.RUNTIME_LOCK, "ai_support/selected.py", DIST + "/RECORD"]
)
def test_tampered_record_member_refuses_even_with_matching_wheel_digest(
    authentication_seam, member
):
    with pytest.raises(ValueError, match="^gateway_expected_sources_input$"):
        capture(rewrite_archive(make_wheel(), member, b"altered\n"))


def test_cancellation_and_preallocation_limits(authentication_seam, monkeypatch):
    arguments = originals(make_wheel())
    arguments["cancel_event"].set()
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        s.capture_expected_sources(**arguments)
    assert authentication_seam == []
    arguments["cancel_event"] = threading.Event()
    arguments["wheel_bytes"] = bytearray(arguments["wheel_bytes"])
    with pytest.raises(ValueError, match="^gateway_expected_sources_input$"):
        s.capture_expected_sources(**arguments)
    for limit, value in (
        ("WHEEL_LIMIT", 1),
        ("PLAN_LIMIT", 1),
        ("SOURCE_LIMIT", 1),
        ("TOTAL_SOURCE_LIMIT", 1),
        ("MODULE_LIMIT", 0),
        ("ROOT_LIMIT", 0),
    ):
        with monkeypatch.context() as patch:
            patch.setattr(s, limit, value)
            with pytest.raises(ValueError, match="^gateway_expected_sources_input$"):
                capture(make_wheel())


def test_capture_rechecks_cancellation_after_wheel_inspection(authentication_seam, monkeypatch):
    arguments = originals(make_wheel())
    real = s.inspect_migration_wheel

    def inspect(raw):
        result = real(raw)
        arguments["cancel_event"].set()
        return result

    monkeypatch.setattr(s, "inspect_migration_wheel", inspect)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        s.capture_expected_sources(**arguments)


def test_capture_rechecks_cancellation_after_plan_before_return(authentication_seam, monkeypatch):
    arguments = originals(make_wheel())
    real = s._plan

    def plan_then_cancel(raw, contents):
        result = real(raw, contents)
        arguments["cancel_event"].set()
        return result

    monkeypatch.setattr(s, "_plan", plan_then_cancel)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        s.capture_expected_sources(**arguments)


def test_originals_are_not_mutated(authentication_seam):
    arguments = originals(make_wheel())
    prior = copy.deepcopy({k: v for k, v in arguments.items() if k != "cancel_event"})
    s.capture_expected_sources(**arguments)
    assert {k: v for k, v in arguments.items() if k != "cancel_event"} == prior
