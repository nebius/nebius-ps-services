from types import SimpleNamespace

import pytest

from nebius_vpngw import release_identity
from nebius_vpngw.deploy import ordinary_remote, release_policy


@pytest.mark.parametrize("evidence", ["journal", "config", "module", "duplicates"])
def test_partial_release_still_blocks_admission(monkeypatch, evidence):
    monkeypatch.setattr(
        release_identity.importlib.metadata,
        "distributions",
        lambda: [SimpleNamespace(metadata={"Name": "nebius-vpngw"}, version="0.6.9")] * 2
        if evidence == "duplicates" else [],
    )
    monkeypatch.setattr(
        release_identity.importlib.util, "find_spec",
        lambda _: object() if evidence == "module" else None,
    )
    monkeypatch.setattr(
        release_identity, "Path",
        lambda name: SimpleNamespace(exists=lambda: (
            evidence == "journal" and name.endswith("operation.json")
            or evidence == "config" and name.endswith("config-resolved.yaml")
        )),
    )
    assert release_identity.observe() == {"state": "unknown", "version": None}
    with pytest.raises(release_policy.ReleaseBlocked):
        release_policy.require(release_identity.observe(), "0.6.9")
    expected = "absent" if evidence == "journal" else "unknown"
    assert release_identity.observe_installation()["state"] == expected


@pytest.mark.parametrize("changed", [
    {"state": "present", "version": "0.6.9"},
    {"state": "unknown", "version": None},
])
def test_quiescence_comparison_retains_installed_release_changes(changed):
    before = {
        "installed_release_identity": {"state": "absent", "version": None},
        "release_identity": {"state": "absent", "version": None},
    }
    after = {**before, "installed_release_identity": changed,
             "release_identity": {"state": "unknown", "version": None}}
    assert ordinary_remote.stable_predecessor(before) != ordinary_remote.stable_predecessor(after)


def _fake_systemctl(behavior):
    """Simulate the live-verified systemctl contract for each query shape.

    Captured on a live gateway (systemd 255): an unknown property such as
    ExecMainStartTimestampRealtime yields no output line, requested property
    order is not preserved, and --timestamp=unix renders @<seconds>.
    """
    import subprocess
    from types import SimpleNamespace

    def run(args, **_kwargs):
        properties = next(
            (value[len("--property=") :] for value in args if value.startswith("--property=")),
            "",
        )
        if behavior == "old-systemd" and "--timestamp=unix" in args:
            return SimpleNamespace(returncode=1, stdout="", stderr="unknown option")
        if "--value" in args:
            lines = []
            if "ActiveState" in properties:
                lines.append("active")
            # Unknown properties such as ExecMainStartTimestampRealtime
            # contribute no line at all.
            return SimpleNamespace(returncode=0, stdout="\n".join(lines) + "\n", stderr="")
        rows = {
            "ExecMainStartTimestamp": (
                "" if behavior == "never-started" else "@1795936769"
            ),
            "ActiveState": "inactive" if behavior == "inactive" else "active",
        }
        stdout = "".join(
            f"{key}={rows[key]}\n" for key in sorted(rows) if key in properties.split(",")
        )
        return SimpleNamespace(returncode=0, stdout=stdout, stderr="")

    run.TimeoutExpired = subprocess.TimeoutExpired
    return run


@pytest.mark.parametrize(
    "behavior,expected",
    [
        ("active", 1795936769.0),
        ("never-started", None),
    ],
)
def test_observe_status_reads_service_start_times_from_systemd(
    monkeypatch, behavior, expected
):
    import subprocess

    monkeypatch.setattr(release_identity, "observe", lambda: {"state": "match"})
    monkeypatch.setattr(
        release_identity.importlib.metadata, "distributions", lambda: iter(())
    )
    monkeypatch.setattr(subprocess, "run", _fake_systemctl(behavior))
    observed = release_identity.observe_status()
    assert observed["services"] == {
        unit: expected for unit in release_identity._PRODUCT_SERVICE_UNITS
    }


@pytest.mark.parametrize("behavior", ["inactive", "old-systemd"])
def test_observe_status_skips_inactive_and_unsupported_hosts(monkeypatch, behavior):
    import subprocess

    monkeypatch.setattr(release_identity, "observe", lambda: {"state": "match"})
    monkeypatch.setattr(
        release_identity.importlib.metadata, "distributions", lambda: iter(())
    )
    monkeypatch.setattr(subprocess, "run", _fake_systemctl(behavior))
    assert release_identity.observe_status()["services"] == {}
