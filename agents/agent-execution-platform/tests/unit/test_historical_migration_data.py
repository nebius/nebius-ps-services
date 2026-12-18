"""Historical byte pin and refusal before ordinary dispatcher effects."""

import hashlib
import io
import json
from importlib.resources import files
from pathlib import Path

import pytest
from tests.unit.test_package import catalog_archives, load_module

from ai_support.db import application_migrations as dispatcher
from ai_support.db import historical_migration_data as owner


def historical():
    return files("ai_support").joinpath(owner.HISTORICAL_PERMISSION_RESOURCE).read_bytes()


def test_exact_retained_input_is_accepted_without_reencoding():
    raw = historical()
    assert len(raw) == 126719
    assert hashlib.sha256(raw).hexdigest() == owner.HISTORICAL_PERMISSION_SHA256
    assert owner.verify_historical_permission_input(raw) is None
    assert len(json.loads(raw)["permissions"]) == 60


class HookBytes(bytes):
    def __len__(self):
        pytest.fail("nonconcrete byte hook called")


@pytest.mark.parametrize(
    "raw",
    [
        None,
        "{}",
        b"",
        b"{}",
        bytearray(b"{}"),
        memoryview(b"{}"),
        HookBytes(b"{}"),
        b"x" * (1024 * 1024 + 1),
    ],
    ids=["none", "text", "empty", "short", "mutable", "view", "subclass", "oversized"],
)
def test_wrong_input_is_rejected_before_hashing_or_byte_hooks(raw):
    with pytest.raises(ValueError, match="^historical_permission_input$"):
        owner.verify_historical_permission_input(raw)


def test_same_size_mutation_and_semantic_reformat_are_rejected():
    raw = historical()
    changed = raw.replace(b"project", b"projecx", 1)
    assert len(changed) == len(raw) and changed != raw
    for candidate in (changed, json.dumps(json.loads(raw)).encode()):
        with pytest.raises(ValueError, match="^historical_permission_input$"):
            owner.verify_historical_permission_input(candidate)


@pytest.mark.parametrize("case", ["missing", "tampered", "oversized"])
def test_dispatch_refuses_bad_fixed_input_before_connection_or_entrypoint(monkeypatch, case):
    calls = []

    class Resource:
        def joinpath(self, path):
            assert path == "data/human-access.json"
            return self

        def open(self, mode):
            assert mode == "rb"
            if case == "missing":
                raise FileNotFoundError("private-path-sentinel")

            class Stream(io.BytesIO):
                def read(self, size=-1):
                    calls.append(size)
                    return super().read(size)

            return Stream(
                b"x" * (owner.HISTORICAL_PERMISSION_BYTES + 1) if case == "oversized" else b"{}"
            )

    class NoConnection:
        def __getattr__(self, _):
            pytest.fail("unverified historical input reached connection")

    monkeypatch.setattr(
        dispatcher,
        "files",
        lambda package: Resource() if package == "ai_support" else pytest.fail("wrong package"),
    )
    monkeypatch.setattr(dispatcher, "import_module", lambda *_: pytest.fail("entrypoint reached"))
    with pytest.raises(ValueError, match="^historical_permission_input$"):
        dispatcher.migrate_application(NoConnection(), None, {})
    assert calls == ([] if case == "missing" else [owner.HISTORICAL_PERMISSION_BYTES + 1])


def test_permission_smoke_binds_both_source_sdist_and_wheel_resources(tmp_path):
    smoke = load_module("permission_data_smoke", "scripts/smoke-wheel.py")
    project = Path(__file__).resolve().parents[2]
    expected = smoke.permission_source_bytes(project)
    source, wheel = catalog_archives(tmp_path, expected)
    result = smoke.verify_permission_archives(source, wheel, expected)
    assert set(result) == {"human-access.json", "current-human-access.json"}
    for name, row in result.items():
        assert (
            row["source_sha256"]
            == row["sdist_sha256"]
            == row["wheel_sha256"]
            == hashlib.sha256(expected[name]).hexdigest()
        )


@pytest.mark.parametrize("name", ["human-access.json", "current-human-access.json"])
@pytest.mark.parametrize("boundary", ["sdist", "wheel"])
@pytest.mark.parametrize("change", ["missing", "reformatted", "duplicate"])
def test_permission_archive_refuses_either_changed_resource(tmp_path, name, boundary, change):
    smoke = load_module("permission_data_smoke", "scripts/smoke-wheel.py")
    expected = smoke.permission_source_bytes(Path(__file__).resolve().parents[2])
    source, wheel = catalog_archives(
        tmp_path, expected, boundary=boundary, changed_name=name, change=change
    )
    with pytest.raises(RuntimeError, match="catalog (source|wheel) archive"):
        smoke.verify_permission_archives(source, wheel, expected)
