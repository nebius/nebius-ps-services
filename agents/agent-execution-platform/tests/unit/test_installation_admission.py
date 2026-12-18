"""Unqualified combined installation rejects without reading or mutating anything."""

import asyncio
import importlib.util
import subprocess
import threading
from pathlib import Path

import pytest

from ai_support.deployment_control.installation import InstallationUnavailable, apply_installation


class UntrustedInputs:
    def __getattribute__(self, name):
        raise AssertionError("unqualified admission inspected supplied inputs")


@pytest.mark.parametrize("cancelled", [False, True])
@pytest.mark.parametrize("input_kind", ["none", "mapping", "untrusted"])
def test_unqualified_installation_rejects_before_any_effect(
    tmp_path, monkeypatch, cancelled, input_kind
):
    original = {"none": None, "mapping": {}, "untrusted": UntrustedInputs()}[input_kind]
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    preserved = private / "existing"
    preserved.write_bytes(b"synthetic-private-data")
    preserved.chmod(0o600)
    before = (preserved.read_bytes(), preserved.stat().st_mode, tuple(private.iterdir()))
    event = threading.Event()
    if cancelled:
        event.set()

    def forbidden(*args, **kwargs):
        raise AssertionError("unqualified installation reached an effect boundary")

    from ai_support.deployment_control import coordination, inputs, installation_inputs

    with monkeypatch.context() as patch:
        for method in ("read_bytes", "read_text", "write_bytes", "write_text", "mkdir", "open"):
            patch.setattr(Path, method, forbidden)
        patch.setattr(subprocess, "Popen", forbidden)
        patch.setattr(asyncio, "create_subprocess_exec", forbidden)
        patch.setattr(inputs, "protected_read", forbidden)
        patch.setattr(installation_inputs, "_capture", forbidden)
        patch.setattr(coordination._Coordinator, "acquire", forbidden)
        patch.setattr(coordination._Coordinator, "submit", forbidden)
        with pytest.raises(InstallationUnavailable, match="^combined_installation_unavailable$"):
            asyncio.run(
                apply_installation(
                    original_inputs=original,
                    target_path=UntrustedInputs(),
                    invocation_path=UntrustedInputs(),
                    private_directory=private,
                    cancel_event=event,
                )
            )
    assert (preserved.read_bytes(), preserved.stat().st_mode, tuple(private.iterdir())) == before


def test_retired_standalone_writers_have_no_importable_runtime_route():
    for module in (
        "foundation_apply",
        "foundation_inputs",
        "foundation_observation",
        "foundation_process",
    ):
        assert importlib.util.find_spec("ai_support.deployment_control." + module) is None
