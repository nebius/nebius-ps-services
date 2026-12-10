"""Bind only native check login hostnames from a verified upstream source tree."""

from __future__ import annotations

import copy
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml

_LOGIN_SCRIPTS = {
    "create-user-nebius": "scripts/create-user.sh",
    "ssh-check": "scripts/ssh-check.sh",
}
_DEFAULT_LOGIN = "login-0.soperator-login-headless-svc.soperator.svc.cluster.local"
_NATIVE_CLUSTER_BINDING = "{{ .Values.slurmClusterRefName }}"


def native_login_commands(source_dir: Path, cluster_name: str) -> dict[str, list[str]]:
    """Derive executable bytes; the caller owns verification of the source tree."""
    chart = source_dir / "helm/soperator-activechecks"
    defaults = yaml.safe_load((chart / "values.yaml").read_text())
    checks = defaults.get("checks") if isinstance(defaults, Mapping) else None
    if not isinstance(checks, Mapping):
        raise ValueError("Native login binding requires the upstream checks contract")
    commands = {}
    for name, filename in _LOGIN_SCRIPTS.items():
        if name not in checks:
            continue
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", cluster_name):
            raise ValueError("Native login binding requires a valid cluster name")
        spec = checks[name].get("k8sJobSpec", {})
        if spec.get("scriptFile") != filename or spec.get("jobContainer", {}).get("command"):
            raise ValueError("Native login script contract changed")
        path = (chart / filename).resolve()
        if not path.is_relative_to(chart.resolve()):
            raise ValueError("Native login script escapes verified chart")
        script = path.read_text()
        if _NATIVE_CLUSTER_BINDING in script and _DEFAULT_LOGIN not in script:
            # From Soperator 5 the chart renders the cluster name into the script
            # itself, so there is no fixed host name to replace.
            continue
        if script.count(_DEFAULT_LOGIN) != 1 or "{{" in script:
            raise ValueError("Native login script hostname contract changed")
        host = f"login-0.{cluster_name}-login-headless-svc.soperator.svc.cluster.local"
        commands[name] = ["bash", "-c", script.replace(_DEFAULT_LOGIN, host)]
    return commands


def _drop_stale_bindings(overrides: dict[str, Any], cluster: str, *, bound: set[str]) -> None:
    """Remove a binding written for a release whose script needed one.

    Values read back from an installed 4.x cluster carry the bound command. A
    release that renders the cluster name itself, or no longer ships the check,
    must not inherit it as if it were an authored override.
    """
    checks = overrides.get("checks")
    if not isinstance(checks, dict):
        return
    host = f"login-0.{cluster}-login-headless-svc.soperator.svc.cluster.local"
    for name in set(_LOGIN_SCRIPTS) - bound:
        check = checks.get(name)
        spec = check.get("k8sJobSpec") if isinstance(check, dict) else None
        container = spec.get("jobContainer") if isinstance(spec, dict) else None
        command = container.get("command") if isinstance(container, dict) else None
        if (
            isinstance(check, dict)
            and isinstance(spec, dict)
            and isinstance(container, dict)
            and isinstance(command, list)
            and len(command) == 3
            and command[:2] == ["bash", "-c"]
            and isinstance(command[2], str)
            and host in command[2]
        ):
            del container["command"]
            if not container:
                del spec["jobContainer"]
            if not spec:
                del check["k8sJobSpec"]
            if not check:
                del checks[name]
    if not checks:
        del overrides["checks"]


def bind_checks_login(values: Mapping[str, Any], source_dir: Path) -> dict[str, Any]:
    """Materialize exact native commands without admitting user script overrides."""
    result = copy.deepcopy(dict(values))
    active = result.get("soperatorActiveChecks", {})
    if active.get("enabled") is not True:
        return result
    cluster = result["slurmCluster"]["overrideValues"]["clusterName"]
    if active.get("overrideValues") is None:
        active["overrideValues"] = {}
    overrides = active["overrideValues"]
    if not isinstance(overrides, dict):
        raise ValueError("Native login binding requires mapping overrides")
    if overrides.get("slurmClusterRefName", cluster) != cluster:
        raise ValueError("Native login binding conflicts with the checks cluster reference")
    overrides.setdefault("slurmClusterRefName", cluster)
    commands = native_login_commands(source_dir, cluster)
    _drop_stale_bindings(overrides, cluster, bound=set(commands))
    for name, command in commands.items():
        check = overrides.setdefault("checks", {}).setdefault(name, {})
        if check.get("enabled") is False:
            continue
        spec = check.setdefault("k8sJobSpec", {})
        if any(key in spec for key in ("script", "scriptRefName", "pythonScript")):
            raise ValueError("Native login binding cannot replace a custom script")
        if "scriptFile" in spec and spec["scriptFile"] != _LOGIN_SCRIPTS[name]:
            raise ValueError("Native login binding cannot replace a custom script file")
        container = spec.setdefault("jobContainer", {})
        if container.get("command") not in (None, command) or container.get("args"):
            raise ValueError("Native login binding cannot replace a custom command")
        container["command"] = command
    return result
