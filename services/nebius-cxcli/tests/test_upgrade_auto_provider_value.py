"""Automatic upgrade targets pick the newest exact provider value and never a floating alias."""

from __future__ import annotations

import pytest

from nebius_cxcli.upgrade_wizard import latest_provider_compatibility_value


def test_auto_picks_the_newest_versioned_preset_beside_a_floating_alias():
    assert (
        latest_provider_compatibility_value(
            ["cuda12.8", "nvidia-latest", "cuda13.0"], field="Nebius drivers preset"
        )
        == "cuda13.0"
    )
    assert latest_provider_compatibility_value(["ubuntu22.04", "ubuntu24.04"], field="OS") == (
        "ubuntu24.04"
    )


def test_auto_keeps_a_single_offered_value_even_when_unversioned():
    assert (
        latest_provider_compatibility_value(["nvidia-latest"], field="Nebius drivers preset")
        == "nvidia-latest"
    )


def test_auto_refuses_when_no_offered_value_carries_a_version():
    with pytest.raises(RuntimeError, match="version order is ambiguous: alpha, beta"):
        latest_provider_compatibility_value(["alpha", "beta"], field="Nebius drivers preset")
    with pytest.raises(RuntimeError, match="returned no OS choices"):
        latest_provider_compatibility_value([], field="OS")
