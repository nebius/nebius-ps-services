"""Current raw vocabulary capture is bounded, fixed-path and separate from M39."""

import hashlib
import inspect
import io
import json
from pathlib import Path

import pytest

from ai_support import human_access_catalog as owner
from ai_support.contracts import DATA


def test_current_raw_catalog_preserves_contract_vocabulary_and_historical_bytes():
    raw = owner.capture_current_catalog()
    assert type(raw) is bytes and raw == (DATA / "current-human-access.json").read_bytes()
    assert (
        raw
        == (Path(__file__).resolve().parents[2] / "docs/contracts/human-access.json").read_bytes()
    )
    current = json.loads(raw)
    historical = json.loads((DATA / "human-access.json").read_bytes())
    assert (len(current["permissions"]), len(current["builtin_roles"])) == (63, 18)
    assert current["builtin_roles"] == historical["builtin_roles"]
    assert {p["key"] for p in current["permissions"]} - {
        p["key"] for p in historical["permissions"]
    } == {"project.knowledge.import", "project.knowledge.manage", "project.knowledge.read"}
    assert hashlib.sha256((DATA / "human-access.json").read_bytes()).hexdigest() == (
        "6580c72d9f2f21135ea616b51a1c756153a0ec7b0e902c4c7c847d3baddc6954"
    )
    assert not inspect.signature(owner.capture_current_catalog).parameters


def test_one_bounded_read_preserves_raw_bytes_and_detaches_snapshot(tmp_path, monkeypatch):
    path = tmp_path / "current-human-access.json"
    raw = b'{ "purpose": "current" }\n' + b" " * 32
    path.write_bytes(raw)
    monkeypatch.setattr(owner, "DATA", tmp_path)
    real = Path.open
    reads = []

    class Observed(io.BytesIO):
        def read(self, size=-1):
            reads.append(size)
            return super().read(size)

    def opened(selected, *args, **kwargs):
        if selected == path:
            assert args == ("rb",)
            return Observed(raw)
        return real(selected, *args, **kwargs)

    monkeypatch.setattr(Path, "open", opened)
    captured = owner.capture_current_catalog()
    assert reads == [1024 * 1024 + 1] and captured == raw
    with real(path, "wb") as stream:
        stream.write(b"changed after capture")
    with real(path, "rb") as stream:
        assert stream.read() == b"changed after capture"
    assert captured == raw


@pytest.mark.parametrize(
    "raw,reason",
    [
        (b"", "bytes"),
        (b"x" * (1024 * 1024 + 1), "bytes"),
        (b"[]", "json"),
        (b"null", "json"),
        (b'{"x":1,"x":2}', "json"),
        (b'{"x":NaN}', "json"),
        (b"\xff", "json"),
        (b"{} trailing", "json"),
    ],
)
def test_invalid_current_resources_refuse_sanitized(tmp_path, monkeypatch, raw, reason):
    (tmp_path / "current-human-access.json").write_bytes(raw)
    monkeypatch.setattr(owner, "DATA", tmp_path)
    with pytest.raises(ValueError, match="^human_access_catalog_" + reason + "$"):
        owner.capture_current_catalog()


def test_missing_current_has_no_historical_fallback(tmp_path, monkeypatch):
    (tmp_path / "human-access.json").write_bytes(b"{}")
    monkeypatch.setattr(owner, "DATA", tmp_path)
    with pytest.raises(ValueError, match="^human_access_catalog_resource$"):
        owner.capture_current_catalog()


def test_exact_one_mib_object_preserves_formatting(tmp_path, monkeypatch):
    raw = b"{}" + b" " * (1024 * 1024 - 2)
    (tmp_path / "current-human-access.json").write_bytes(raw)
    monkeypatch.setattr(owner, "DATA", tmp_path)
    assert owner.capture_current_catalog() == raw
