"""Original input bounds survive retirement of the standalone foundation writer."""

import dataclasses
import hashlib

import pytest

from ai_support.deployment_control import installation_inputs as owner


@pytest.fixture
def original(tmp_path):
    values = {}
    for field in dataclasses.fields(owner.InstallationOriginalInputs):
        if field.type == "bytes":
            values[field.name] = b"{}"
        elif field.type == "str":
            values[field.name] = "synthetic"
        elif field.type == "Path":
            values[field.name] = tmp_path
        else:
            values[field.name] = ()
    return owner.InstallationOriginalInputs(**values)


def test_original_carrier_is_closed_frozen_and_has_no_qualification(original):
    assert owner._capture(original) is original
    with pytest.raises(dataclasses.FrozenInstanceError):
        original.raw_plan = b"{}"
    assert not hasattr(original, "approved")
    for value in ({}, object(), lambda: original):
        with pytest.raises(ValueError):
            owner._capture(value)


@pytest.mark.parametrize(
    "field",
    [
        "raw_registry",
        "raw_plan",
        "release_trust_policy",
        "raw_manifest",
        "raw_payload",
        "raw_record",
    ],
)
def test_empty_oversized_mutable_original_bytes_fail(original, field):
    for value in (b"", bytearray(b"{}"), b"x" * (owner.MAX_BYTES + 1)):
        with pytest.raises(ValueError):
            owner._capture(dataclasses.replace(original, **{field: value}))


@pytest.mark.parametrize(
    "field",
    ["payload_paths", "evidence_paths", "historical_manifest_inputs", "artifact_bytes_by_id"],
)
def test_mutable_or_duplicate_file_maps_fail(original, field):
    for value in ([], {"key": "value"}, (("key", "value"), ("key", "value"))):
        with pytest.raises(ValueError):
            owner._capture(dataclasses.replace(original, **{field: value}))


def test_historical_manifest_requires_exact_bytes_and_identity(original):
    history = owner.InstallationHistoryInput(b"{}", b"signature", b"public", b"bundle")
    digest = hashlib.sha256(history.raw_manifest).hexdigest()
    owner._capture(dataclasses.replace(original, historical_manifest_inputs=((digest, history),)))
    with pytest.raises(ValueError, match="installation_history"):
        owner._capture(
            dataclasses.replace(original, historical_manifest_inputs=(("a" * 64, history),))
        )
    with pytest.raises(ValueError):
        owner._capture(
            dataclasses.replace(
                original,
                historical_manifest_inputs=(
                    (digest, dataclasses.replace(history, raw_manifest=bytearray(b"{}"))),
                ),
            )
        )


def test_regular_reader_rejects_links_empty_nonfiles_and_oversize(tmp_path):
    regular = tmp_path / "input"
    regular.write_bytes(b"approved")
    assert owner._read_regular(regular, 8) == b"approved"
    with pytest.raises(ValueError):
        owner._read_regular(regular, 7)
    link = tmp_path / "link"
    link.symlink_to(regular)
    with pytest.raises(OSError):
        owner._read_regular(link, 8)
    regular.write_bytes(b"")
    with pytest.raises(ValueError):
        owner._read_regular(regular, 8)
