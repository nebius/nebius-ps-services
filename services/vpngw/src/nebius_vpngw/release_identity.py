"""Read installed release metadata without importing installed product code."""

from __future__ import annotations

import importlib.metadata
import importlib.util
import re
from pathlib import Path


def observe_installation() -> dict:
    """Fingerprint installed release evidence independently of transaction state."""
    versions = []
    try:
        for distribution in importlib.metadata.distributions():
            name = distribution.metadata["Name"] or ""
            if re.sub(r"[-_.]+", "-", name).lower() == "nebius-vpngw":
                versions.append(distribution.version)
        if len(versions) == 1 and isinstance(versions[0], str) and versions[0]:
            return {"state": "present", "version": versions[0]}
        if versions or importlib.util.find_spec("nebius_vpngw") is not None:
            return {"state": "unknown", "version": None}
        if Path("/etc/nebius-vpngw/config-resolved.yaml").exists():
            return {"state": "unknown", "version": None}
    except (ValueError, TypeError, KeyError, AttributeError, OSError, ImportError):
        return {"state": "unknown", "version": None}
    return {"state": "absent", "version": None}


def observe() -> dict:
    """Keep an incomplete transaction fail-closed at release admission."""
    installed = observe_installation()
    if installed["state"] == "absent":
        try:
            if Path("/var/lib/nebius-vpngw/runtime-migration/operation.json").exists():
                return {"state": "unknown", "version": None}
        except OSError:
            return {"state": "unknown", "version": None}
    return installed


_PRODUCT_SERVICE_UNITS = (
    "nebius-vpngw-vm-ha.service",
    "nebius-vpngw-agent.service",
    "nebius-vpngw-health-monitor.service",
    "strongswan.service",
    "frr.service",
)


def observe_status() -> dict:
    """Status-only extension of observe(): running-service release evidence.

    Adds the installed metadata timestamp and each active product service's
    main-process start time so status can flag services that predate the
    installed release (restart pending). Release admission keeps observe().
    """

    value = dict(observe())
    installed_at = None
    try:
        for distribution in importlib.metadata.distributions():
            name = distribution.metadata["Name"] or ""
            if re.sub(r"[-_.]+", "-", name).lower() == "nebius-vpngw":
                path = getattr(distribution, "_path", None)
                if path is not None:
                    stamps = [child.stat().st_mtime for child in Path(path).iterdir()]
                    if stamps:
                        installed_at = max(stamps)
    except (ValueError, TypeError, KeyError, AttributeError, OSError, ImportError):
        installed_at = None
    services: dict[str, float | None] = {}
    import subprocess

    for unit in _PRODUCT_SERVICE_UNITS:
        try:
            # Key=value output: systemctl does not preserve requested property
            # order, so --value is unsafe for multiple properties. The unix
            # timestamp format renders "@<seconds>"; a host too old for it
            # (systemd < 247) fails the whole command and is skipped, which
            # keeps the pre-existing degraded behavior there.
            result = subprocess.run(
                [
                    "systemctl",
                    "show",
                    unit,
                    "--property=ActiveState,ExecMainStartTimestamp",
                    "--timestamp=unix",
                ],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if result.returncode != 0:
                continue
            values = dict(
                line.split("=", 1) for line in result.stdout.splitlines() if "=" in line
            )
            if values.get("ActiveState") != "active":
                continue
            raw = values.get("ExecMainStartTimestamp", "").strip()
            started = raw.removeprefix("@") if raw.startswith("@") else ""
            services[unit] = float(started) if started.isdigit() and int(started) > 0 else None
        except (OSError, ValueError, subprocess.SubprocessError):
            continue
    value["installed_at"] = installed_at
    value["services"] = services
    return value
