"""Approved, staged Ubuntu runtime replacement inside the existing apply owners.

No package resolution occurs after inhibition. Partial dpkg effects roll forward
from durable, hash-bound archives; failures retain startup inhibition.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import math
import os
import re
import selectors
import shlex
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from contextvars import ContextVar
from pathlib import Path
from typing import Any

ROOT = Path("/var/lib/nebius-vpngw/runtime-migration")
STATE = ROOT / "operation.json"
TOKEN = Path("/run/nebius-vpngw/runtime-activation.json")
POLICY = Path("/usr/sbin/policy-rc.d")
REQUIRED = (
    "charon-systemd",
    "strongswan-swanctl",
    "strongswan-pki",
    "libcharon-extra-plugins",
    "nftables",
)
LEGACY = ("strongswan", "strongswan-starter", "strongswan-charon")
REPAIR_REQUIRED = (
    *REQUIRED,
    "frr",
    "frr-pythontools",
    "libstrongswan",
    "strongswan-libcharon",
    "libstrongswan-standard-plugins",
    "python3-pip",
    "python3-setuptools",
    "python3-wheel",
)
UNITS = (
    "nebius-vpngw-underlay.service",
    "strongswan.service",
    "strongswan-starter.service",
    "strongswan-swanctl.service",
    "frr.service",
    "nebius-vpngw-agent.service",
    "nebius-vpngw-health-monitor.service",
    "nebius-vpngw-fix-routes.service",
    "nebius-vpngw-fix-routes.timer",
    "nebius-vpngw-vm-ha.service",
    "nebius-vpngw-vm-ha-rearm.service",
)
SCHEMA = "nebius-vpngw.runtime-migration.v1"
POLICY_BYTES = b"#!/bin/sh\n# nebius-vpngw approved runtime transaction\nexit 101\n"


def product_install_command(wheel: Path) -> list[str]:
    """One product distribution; dependency shadowing has a separate owner."""
    return [
        sys.executable,
        "-B",
        "-m",
        "pip",
        "install",
        "--no-index",
        "--no-deps",
        "--force-reinstall",
        "--break-system-packages",
        str(wheel),
    ]


def digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


# Mutation execution belongs to the existing ordinary/HA operation journal.
COMMAND = None
CHECK = None
PYTHON_PREPARE = None

APT_REFRESH_TIMEOUT = 180
OBSERVATION_CLEANUP_RESERVE = 10
APT_STDERR_LIMIT = 64 * 1024
# Foreign dpkg runs (for example an agent updater) are usually seconds long.
# Re-audit briefly instead of refusing the first sample, never past this bound.
PACKAGE_WORK_WAIT = 30
PACKAGE_WORK_POLL = 2
OBSERVATION_DEADLINE: ContextVar[float | None] = ContextVar(
    "package_observation_deadline", default=None
)


class ObservationDeadline(TimeoutError):
    code = "package_observation_deadline"

    def __init__(self) -> None:
        super().__init__(self.code)


class ObservationInterrupted(TimeoutError):
    code = "package_observation_interrupted"

    def __init__(self) -> None:
        super().__init__(self.code)


class RepositoryFailure(RuntimeError):
    CATEGORIES = frozenset(
        {
            "timeout",
            "dns",
            "transport",
            "tls",
            "signature",
            "metadata_time",
            "configuration",
            "unknown",
        }
    )

    def __init__(self, category: str) -> None:
        if category not in self.CATEGORIES:
            raise ValueError("Unknown repository failure category")
        self.category = category
        self.code = "apt_repository_" + category
        super().__init__("Signed Ubuntu repository metadata is unavailable")


class CommandFailure(RuntimeError):
    def __init__(self, category: str = "unknown") -> None:
        self.category = category
        super().__init__("runtime package observation failed")


class PackageWorkInProgress(RuntimeError):
    """`dpkg --audit` still reports package work this product does not own."""

    code = "package_work_in_progress"

    def __init__(self) -> None:
        super().__init__("unowned incomplete package work requires reconciliation")


OBSERVATION_CODES = frozenset(
    {
        ObservationDeadline.code,
        ObservationInterrupted.code,
        PackageWorkInProgress.code,
        *("apt_repository_" + category for category in RepositoryFailure.CATEGORIES - {"unknown"}),
    }
)


def observation_code(error: Exception) -> str | None:
    """Only typed, closed diagnostics cross a streamed guest boundary."""
    if isinstance(error, (ObservationDeadline, ObservationInterrupted, PackageWorkInProgress)):
        return error.code
    if isinstance(error, RepositoryFailure) and error.category != "unknown":
        return error.code
    return None


@contextlib.contextmanager
def observation_budget(deadline: float | None = None) -> Iterator[None]:
    """Scope only package observations, never a durable installation worker."""
    parent = OBSERVATION_DEADLINE.get()
    cutoff = (
        deadline - OBSERVATION_CLEANUP_RESERVE
        if deadline is not None and math.isfinite(deadline)
        else None
    )
    if parent is not None:
        cutoff = parent if cutoff is None else min(parent, cutoff)
    token = OBSERVATION_DEADLINE.set(cutoff)
    try:
        observation_remaining()
        yield
        observation_remaining()
    finally:
        OBSERVATION_DEADLINE.reset(token)


def observation_remaining() -> float:
    deadline = OBSERVATION_DEADLINE.get()
    remaining = float("inf") if deadline is None else deadline - time.monotonic()
    if remaining <= 0:
        raise ObservationDeadline()
    return remaining


def classify_apt_stderr(raw: bytes | bytearray, *, truncated: bool = False) -> str:
    """Conservative English APT predicates; raw diagnostics never leave memory."""
    if truncated:
        return "unknown"
    categories: set[str] = set()
    patterns = {
        "dns": r"temporary failure resolving|could not resolve",
        "transport": r"could not connect|unable to connect|connection (?:timed out|refused|failed)|network is unreachable",
        "tls": r"certificate verification failed|certificate issuer is unknown|could not handshake|tls (?:connection|handshake)",
        "signature": r"no_pubkey|badsig|expkeysig|revkeysig|signatures? (?:couldn't|could not) be verified|signatures were invalid|repository .+ is not signed",
        "metadata_time": r"release file .+ (?:is expired|is not valid yet)",
        "configuration": r"does not have a release file|malformed (?:entry|line)|type .+ is not known|conflicting values set for option|404\s+not found",
    }
    for line in raw.decode("utf-8", errors="replace").lower().splitlines():
        # Ignore the generic summary following a specific error. Unknown error
        # lines make the whole diagnosis unknown instead of hiding a second cause.
        if not line.strip() or "some index files failed to download" in line:
            continue
        matched = {category for category, pattern in patterns.items() if re.search(pattern, line)}
        if matched:
            categories.update(matched)
        elif line.startswith(("e:", "w:", "err:")):
            return "unknown"
    return next(iter(categories)) if len(categories) == 1 else "unknown"


@contextlib.contextmanager
def defer_control_signals() -> Iterator[None]:
    """Deliver managed cancellation only after the caller owns its new child.

    The caller must enclose this context in its child-cleanup try/finally.
    Deferring handlers, rather than blocking signals at fork, leaves the child's
    signal mask unchanged. Default/ignored handlers and non-main threads retain
    their existing behavior.
    """
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    handlers = {}
    pending = []

    def defer(signum, frame):
        pending.append((signum, frame))

    try:
        for signum in (signal.SIGALRM, signal.SIGTERM, signal.SIGHUP):
            handler = signal.getsignal(signum)
            if callable(handler):
                handlers[signum] = handler
                signal.signal(signum, defer)
        yield
    finally:
        # Restore every handler before a pending signal can interrupt restoration.
        mask = signal.pthread_sigmask(signal.SIG_BLOCK, set(handlers))
        try:
            for signum, handler in handlers.items():
                signal.signal(signum, handler)
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, mask)
        for signum, frame in pending:
            handlers[signum](signum, frame)


def run(
    args: list[str], *, timeout: float = 60, cwd: Path | None = None, apt_diagnostics: bool = False
) -> str:
    remaining = observation_remaining()
    request_limited = remaining <= timeout
    timeout = min(timeout, remaining)
    if COMMAND is not None and cwd is None:
        if CHECK is not None:
            CHECK()
        try:
            return COMMAND(args, limit=min(timeout, observation_remaining()))[1]
        except TimeoutError:
            observation_remaining()
            raise
    deadline = min(time.monotonic() + timeout, OBSERVATION_DEADLINE.get() or float("inf"))
    child = None
    try:
        with defer_control_signals():
            child = subprocess.Popen(
                args,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE if apt_diagnostics else subprocess.DEVNULL,
                cwd=cwd,
                start_new_session=True,
                env={**os.environ, "LC_ALL": "C", "DEBIAN_FRONTEND": "noninteractive"},
            )
        output = bytearray()
        diagnostic = bytearray()
        truncated = False
        assert child.stdout is not None
        with selectors.DefaultSelector() as selector:
            selector.register(child.stdout, selectors.EVENT_READ)
            if child.stderr is not None:
                selector.register(child.stderr, selectors.EVENT_READ)
            while selector.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    if request_limited:
                        raise ObservationDeadline()
                    raise TimeoutError("runtime package observation deadline expired")
                for key, _events in selector.select(min(remaining, 0.1)):
                    chunk = os.read(key.fd, 65536)
                    if not chunk:
                        selector.unregister(key.fileobj)
                    elif key.fileobj is child.stdout:
                        output.extend(chunk)
                        if len(output) > 4 * 1024 * 1024:
                            raise RuntimeError("runtime package observation exceeds limit")
                    else:
                        space = APT_STDERR_LIMIT - len(diagnostic)
                        truncated = truncated or len(chunk) > space
                        diagnostic.extend(chunk[:space])
        try:
            status = child.wait(timeout=max(0.001, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            if request_limited:
                raise ObservationDeadline() from None
            raise TimeoutError("runtime package observation deadline expired") from None
        if status:
            raise CommandFailure(classify_apt_stderr(diagnostic, truncated=truncated))
        return output.decode()
    finally:
        # A second control signal must not interrupt collection of an owned child.
        previous_mask = signal.pthread_sigmask(
            signal.SIG_BLOCK, {signal.SIGALRM, signal.SIGTERM, signal.SIGHUP}
        )
        try:
            if child is not None:
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                child.wait(timeout=5)
        finally:
            if child is not None and child.stdout is not None:
                child.stdout.close()
            if child is not None and child.stderr is not None:
                child.stderr.close()
            signal.pthread_sigmask(signal.SIG_SETMASK, previous_mask)


def policy_payload() -> dict | None:
    try:
        info = POLICY.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        raise RuntimeError("existing startup policy is unsafe")
    return {
        "content": base64.b64encode(POLICY.read_bytes()).decode(),
        "mode": stat.S_IMODE(info.st_mode),
    }


def policy_identity(payload: dict | None) -> dict | None:
    if payload is None:
        return None
    if not (
        isinstance(payload, dict)
        and set(payload) == {"content", "mode"}
        and isinstance(payload["content"], str)
        and type(payload["mode"]) is int
        and 0 <= payload["mode"] <= 0o7777
        and not payload["mode"] & 0o022
    ):
        raise RuntimeError("saved startup policy is unsafe")
    try:
        raw = base64.b64decode(payload["content"], validate=True)
    except ValueError as error:
        raise RuntimeError("saved startup policy is malformed") from error
    return {"sha256": hashlib.sha256(raw).hexdigest(), "mode": payload["mode"]}


def policy_snapshot() -> dict | None:
    """Only metadata leaves the guest; rollback bytes stay in its local journal."""
    return policy_identity(policy_payload())


def command_policy(raw: str) -> dict[str, Any]:
    """Keep executable policy, excluding systemd's per-invocation statistics."""
    result: dict[str, Any] = {}
    for line in raw.splitlines():
        key, separator, value = line.partition("=")
        if not separator:
            raise RuntimeError("invalid effective unit policy")
        if key.startswith("Exec"):
            records = re.findall(
                r"\{ path=([^;]+?) ; argv\[\]=(.*?) ; ignore_errors=([^;]+?) ;.*?\}", value
            )
            if value and not records:
                raise RuntimeError("unrecognized effective startup command")
            # systemctl emits repeated property lines for command arrays on
            # supported Ubuntu releases. Preserve every command in order.
            result.setdefault(key, []).extend(list(record) for record in records)
        else:
            result[key] = value
    return result


def unit_policy() -> dict:
    # Capture effective startup commands and operator masks/enabling. ActiveState
    # is deliberately not approval identity; quiescence is checked by the owner.
    return {
        name: command_policy(
            run(
                [
                    "systemctl",
                    "show",
                    "--all",
                    name,
                    "--property=LoadState",
                    "--property=UnitFileState",
                    "--property=FragmentPath",
                    "--property=DropInPaths",
                    "--property=ExecStart",
                    "--property=ExecStartPost",
                    "--property=ExecReload",
                ]
            )
        )
        for name in (*UNITS, "nebius-vpngw-vm-ha-guard.service", "nebius-vpngw-ingress.service")
    }


def startup_states(approved: dict) -> dict[str, str]:
    result = {
        name: value.get("UnitFileState", "") for name, value in approved["unit_policy"].items()
    }
    # The canonical daemon inherits the old daemon's boot policy, not the
    # package maintainer's default for a newly installed unit.
    if approved["before"].get("strongswan-starter", [None, None]) not in (None, [None, None]):
        previous = result.get("strongswan-starter.service", "")
        if previous in {"enabled", "enabled-runtime", "disabled", "masked", "masked-runtime"}:
            result["strongswan.service"] = previous
    return result


def units_to_enable(names: list[str]) -> list[str]:
    value = state()
    previous = startup_states(value["plan"]) if value is not None else {}
    return [
        name
        for name in names
        if previous.get(name, "") not in {"disabled", "masked", "masked-runtime", "enabled-runtime"}
    ]


def enable_units(names: list[str]) -> None:
    """Used by existing activation owners; preserve operator boot policy."""
    names = units_to_enable(names)
    if names:
        run(["systemctl", "enable", *names])


def preserve_unit_policy(approved: dict) -> None:
    current = unit_policy()
    for name, previous in startup_states(approved).items():
        if name in {"strongswan-starter.service", "strongswan-swanctl.service"}:
            continue
        observed = current.get(name, {})
        if observed.get("LoadState") == "not-found" or observed.get("UnitFileState") == previous:
            continue
        if previous == "disabled":
            run(["systemctl", "disable", name])
        elif previous == "enabled-runtime":
            run(["systemctl", "disable", name])
            run(["systemctl", "enable", "--runtime", name])


def unlink(path: Path) -> None:
    path.unlink(missing_ok=True)
    fd = os.open(path.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write(path: Path, data: bytes, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    for parent in (path.parent, *path.parent.parents):
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o022:
            raise RuntimeError("runtime transaction parent is unsafe")
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise RuntimeError("runtime transaction path is unsafe")
    fd, name = tempfile.mkstemp(prefix=".runtime-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        fd = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        Path(name).unlink(missing_ok=True)


def save(value: dict) -> None:
    write(STATE, json.dumps(value, sort_keys=True).encode())


def state() -> dict | None:
    try:
        info = STATE.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise RuntimeError("runtime transaction state is unsafe")
    value = json.loads(STATE.read_text())
    if (
        not isinstance(value, dict)
        or value.get("schema") != SCHEMA
        or value.get("phase")
        not in {
            "prepared",
            "inhibited",
            "packages",
            "installed",
            "activating",
            "releasing",
            "complete",
        }
        or (
            "package_step" in value
            and (
                value["phase"] != "packages"
                or value["package_step"] not in {"remove", "unpack", "configure", "verify"}
            )
        )
        or value.get("plan_digest") != digest(value.get("plan"))
        or not re.fullmatch(r"[a-f0-9]{32}", value.get("operation", ""))
    ):
        raise RuntimeError("runtime transaction identity is invalid")
    validate_plan(value["plan"])
    return value


def record_asset_ownership(operation: str, wheel: str, assets: dict) -> None:
    """Publish verified full-repair ownership through the runtime asset owner."""
    if not re.fullmatch(r"[a-f0-9]{32}", operation) or not re.fullmatch(r"[a-f0-9]{64}", wheel):
        raise RuntimeError("asset_retirement_unproven")
    value = {
        "phase": "complete",
        "operation": operation,
        "manifest": {"wheel_sha256": wheel, "assets": assets},
    }
    write(
        ROOT / "asset-ownership.json",
        json.dumps(
            {"schema": "nebius-vpngw.asset-ownership.v1", "value": value, "sha256": digest(value)},
            sort_keys=True,
        ).encode(),
    )


def completed_asset_predecessor() -> dict | None:
    value = state()
    if value is not None:
        return value if value["phase"] == "complete" else None
    path = ROOT / "asset-ownership.json"
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.geteuid()
        or stat.S_IMODE(info.st_mode) != 0o600
        or any(parent.is_symlink() for parent in path.parents)
    ):
        raise RuntimeError("asset_retirement_unproven")
    saved = json.loads(path.read_bytes())
    value = saved["value"]
    if (
        saved["schema"] != "nebius-vpngw.asset-ownership.v1"
        or saved["sha256"] != digest(value)
        or value["phase"] != "complete"
    ):
        raise RuntimeError("asset_retirement_unproven")
    return value


def asset_retirement(
    manifest: dict, previous: dict | None, *, superseded_sha256: str | None = None
) -> dict:
    """Freeze completed or exactly superseded ownership before replacing its journal."""
    if "asset_retirement" in manifest:
        return manifest["asset_retirement"]
    if superseded_sha256 is not None and not (
        previous is not None
        and previous["phase"] in {"installed", "activating", "complete"}
        and digest(previous) == superseded_sha256
    ):
        raise RuntimeError("corrective runtime predecessor differs")
    if previous is None or (previous["phase"] != "complete" and superseded_sha256 is None):
        return {"predecessor": None, "removals": {}}
    owned = previous["manifest"]["assets"]
    if previous["phase"] != "complete":
        # An installed predecessor may still owe its own retirement. Preserve
        # that ownership too; its newly published assets take precedence.
        owned = {
            **previous["manifest"].get("asset_retirement", {}).get("removals", {}),
            **owned,
        }
    removals = json.loads(
        json.dumps({path: item for path, item in owned.items() if path not in manifest["assets"]})
    )
    return {
        "predecessor": {
            "operation": previous["operation"],
            "wheel_sha256": previous["manifest"]["wheel_sha256"],
            "assets_sha256": digest(owned),
        }
        if removals
        else None,
        "removals": removals,
    }


def verify_asset_retirement(plan: dict) -> None:
    if not isinstance(plan, dict) or set(plan) != {"predecessor", "removals"}:
        raise RuntimeError("asset_retirement_unproven")
    if plan["removals"] and not isinstance(plan["predecessor"], dict):
        raise RuntimeError("asset_retirement_unproven")
    for name, item in plan["removals"].items():
        path = Path(name)
        if (
            not path.is_absolute()
            or ".." in path.parts
            or not item["member"].startswith("nebius_vpngw/")
            or not re.fullmatch(r"[a-f0-9]{64}", item["sha256"])
            or item["mode"] not in {0o644, 0o755}
            or not re.fullmatch(
                r"(?:/etc/systemd/system/nebius-vpngw-[a-z0-9-]+\.(?:service|timer)"
                r"|/etc/systemd/system/(?:nebius-vpngw-[a-z0-9-]+|strongswan|frr|ufw)\.service\.d/[a-z0-9-]+\.conf"
                r"|/usr/local/(?:bin|lib)/nebius-vpngw-[a-z0-9_.-]+"
                r"|/usr/local/bin/setup-vpngw-firewall\.sh"
                r"|/usr/lib/tmpfiles.d/nebius-vpngw-[a-z0-9-]+\.conf)",
                name,
            )
            or any(parent.is_symlink() for parent in path.parents)
        ):
            raise RuntimeError("asset_retirement_unproven")
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != 0
            or info.st_gid != 0
            or stat.S_IMODE(info.st_mode) != item["mode"]
            or hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]
        ):
            raise RuntimeError("asset_retirement_changed")


def retire_assets(manifest: dict) -> None:
    """Run under the existing deployment locks after successor boot protection."""
    plan = manifest.get("asset_retirement", {"predecessor": None, "removals": {}})
    if not plan["removals"]:
        return
    value = state()
    if value is None or value["manifest"] != manifest:
        raise RuntimeError("asset_retirement_unproven")
    retire_owned_assets(plan)


def disable_missing_owned_unit(path: Path) -> None:
    """systemctl disable cannot unlink enablement when the unit file is absent."""
    links = []
    for directory in (*path.parent.glob("*.wants"), *path.parent.glob("*.requires")):
        link = directory / path.name
        try:
            info = link.lstat()
        except FileNotFoundError:
            continue
        parent = directory.lstat()
        if (
            not stat.S_ISDIR(parent.st_mode)
            or parent.st_uid != 0
            or parent.st_gid != 0
            or parent.st_mode & 0o022
            or not stat.S_ISLNK(info.st_mode)
            or info.st_uid != 0
            or info.st_gid != 0
            or os.path.normpath(str(link.parent / os.readlink(link))) != str(path)
        ):
            raise RuntimeError("asset_retirement_unproven")
        links.append(link)
    for link in links:
        unlink(link)
    run(["systemctl", "daemon-reload"])


def retire_owned_assets(plan: dict) -> None:
    """Caller owns a frozen journal and the deployment/boot fencing barrier."""
    verify_asset_retirement(plan)
    if not plan["removals"]:
        return
    units = [
        Path(name) for name in plan["removals"] if Path(name).parent == Path("/etc/systemd/system")
    ]
    # Disable timer triggers before stopping their services; unlink only after
    # the entire obsolete set is quiescent.
    for path in sorted(units, key=lambda path: (path.suffix != ".timer", path.name)):
        if not re.fullmatch(r"nebius-vpngw-[a-z0-9-]+\.(service|timer)", path.name):
            raise RuntimeError("asset_retirement_unproven")
        for action, property_name, allowed in (
            ("stop", "ActiveState", {"inactive", "failed"}),
            ("disable", "UnitFileState", {"disabled", "static", "masked", ""}),
        ):
            try:
                run(["systemctl", action, path.name])
            except RuntimeError:
                if action == "disable" and not path.exists():
                    disable_missing_owned_unit(path)
                # A previously unlinked unit may no longer be loadable.
                # Its authoritative state, not file absence, proves safety.
                if (
                    run(
                        [
                            "systemctl",
                            "show",
                            path.name,
                            "--property=" + property_name,
                            "--value",
                        ]
                    ).strip()
                    not in allowed
                ):
                    raise
            if (
                run(
                    ["systemctl", "show", path.name, "--property=" + property_name, "--value"]
                ).strip()
                not in allowed
            ):
                raise RuntimeError("asset_retirement_changed")
    for name in sorted(plan["removals"]):
        path = Path(name)
        if not path.exists():
            continue
        verify_asset_retirement(plan)
        unlink(path)
    run(["systemctl", "daemon-reload"])
    for path in units:
        if run(
            ["systemctl", "show", path.name, "--property=ActiveState", "--value"]
        ).strip() not in {"inactive", "failed"}:
            raise RuntimeError("asset_retirement_changed")
    if any(Path(name).exists() or Path(name).is_symlink() for name in plan["removals"]):
        raise RuntimeError("asset_retirement_changed")


def packages(*, deadline: float | None = None) -> dict[str, list[str]]:
    def remaining() -> float:
        value = 60.0 if deadline is None else min(60.0, deadline - time.monotonic())
        if value <= 0:
            raise TimeoutError("runtime package observation deadline expired")
        return value

    architecture = run(["dpkg", "--print-architecture"], timeout=remaining()).strip()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", architecture):
        raise RuntimeError("native package architecture is unavailable")
    output = run(
        ["dpkg-query", "-W", "-f=${binary:Package}\t${Version}\t${db:Status-Status}\\n"],
        timeout=remaining(),
    )
    result = {}
    for line in output.splitlines():
        name, version, status = line.split("\t")
        # APT uses an unqualified name for the native architecture; dpkg adds
        # the architecture to Multi-Arch:same packages. Keep foreign packages
        # qualified so they can never satisfy a native runtime dependency.
        name = name.removesuffix(":" + architecture)
        if status != "not-installed":
            result[name] = [version, status]
    return result


def native() -> dict[str, Any]:
    current = packages()
    result: dict[str, Any] = {
        "packages": {k: current.get(k) for k in (*REQUIRED, *LEGACY)},
        "ready": False,
    }
    try:
        effective = run(
            [
                "systemctl",
                "show",
                "--all",
                "strongswan.service",
                "--property=ExecStart",
                "--property=ExecStartPost",
                "--property=ExecReload",
                "--property=ActiveState",
            ]
        )
        result["unit"] = effective
        policy = command_policy(effective)
        pid = run(
            ["systemctl", "show", "strongswan.service", "--property=MainPID", "--value"]
        ).strip()
        executable = os.readlink(f"/proc/{int(pid)}/exe") if int(pid) > 0 else ""
        result["executable"] = executable
        result["ready"] = bool(
            all(current.get(k, [None, None])[1] == "installed" for k in REQUIRED)
            and all(
                current.get(k, [None, None])[1] not in {"installed", "unpacked", "half-configured"}
                for k in LEGACY
            )
            and executable == "/usr/sbin/charon-systemd"
            and policy.get("ActiveState") == "active"
            and policy.get("ExecStart")
            == [["/usr/sbin/charon-systemd", "/usr/sbin/charon-systemd", "no"]]
            and policy.get("ExecReload", []) == []
            and policy.get("ExecStartPost")
            == [["/usr/bin/chmod", "/usr/bin/chmod 0600 /run/charon.vici", "no"]]
            and stat.S_ISSOCK(Path("/run/charon.vici").stat().st_mode)
            and Path("/run/charon.vici").stat().st_uid == 0
            and stat.S_IMODE(Path("/run/charon.vici").stat().st_mode) == 0o600
        )
    except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired):
        result["unit"] = result.get("unit", "unavailable")
    return result


@contextlib.contextmanager
def apt_indexes() -> Iterator[list[str]]:
    """Resolve current signed repositories without changing system APT state.

    A long-lived gateway's cached package versions may have disappeared from
    its mirrors. All index/cache/log writes stay in this temporary workspace;
    global update hooks must not perform unrelated effects during a preview.
    """
    with tempfile.TemporaryDirectory(prefix="vpngw-apt-indexes-") as temporary:
        directory = Path(temporary)
        directory.chmod(0o755)  # Public metadata; retain APT's _apt sandbox.
        (directory / "lists").mkdir(mode=0o755)
        (directory / "log").mkdir(mode=0o755)
        config = directory / "apt.conf"
        config.write_text(
            "#clear APT::Update::Pre-Invoke;\n"
            "#clear APT::Update::Post-Invoke;\n"
            "#clear APT::Update::Post-Invoke-Success;\n"
            f'Dir::State::lists "{directory / "lists"}";\n'
            f'Dir::Log "{directory / "log"}";\n'
            'Dir::Cache::pkgcache "";\n'
            'Dir::Cache::srcpkgcache "";\n'
            'APT::Update::Error-Mode "any";\n'
            'Acquire::Languages "none";\n'
            'Acquire::AllowInsecureRepositories "false";\n'
            'Acquire::AllowDowngradeToInsecureRepositories "false";\n'
            'APT::Get::AllowUnauthenticated "false";\n'
        )
        options = ["-c", str(config)]
        try:
            run(
                ["apt-get", *options, "update", "-qq"],
                timeout=APT_REFRESH_TIMEOUT,
                cwd=directory,
                apt_diagnostics=True,
            )
        except (ObservationDeadline, ObservationInterrupted):
            raise
        except TimeoutError:
            raise RepositoryFailure("timeout") from None
        except CommandFailure as error:
            raise RepositoryFailure(error.category) from None
        except RuntimeError:
            raise RepositoryFailure("unknown") from None
        yield options


def plan(parent: str | None = None, *, deadline: float | None = None) -> dict:
    with observation_budget(deadline):
        existing = state()
        if existing is not None and pending(parent) is not None:
            return existing["plan"]
        return plan_current()


def settled_packages(*, reinstall: bool = False) -> dict[str, list[str]]:
    """Read packages once no foreign dpkg work is incomplete; never plan over it.

    A non-empty audit is re-sampled for at most PACKAGE_WORK_WAIT seconds,
    inside the enclosing observation budget and without consuming the allowance
    a later APT metadata refresh may need. Persisting work raises the typed,
    retryable PackageWorkInProgress refusal. Reinstall (confirmed repair)
    keeps its existing contract and does not gate on the audit.
    """
    if reinstall:
        current = packages()
        run(["dpkg", "--audit"])
        return current

    until = None
    while True:
        try:
            limit = 60.0 if until is None else min(60.0, until - time.monotonic())
            if limit <= 0:
                raise PackageWorkInProgress()
            busy = run(["dpkg", "--audit"], timeout=limit).strip()
            if until is not None and time.monotonic() >= until:
                raise PackageWorkInProgress()
            if not busy:
                current = packages() if until is None else packages(deadline=until)
                if until is not None and time.monotonic() >= until:
                    raise PackageWorkInProgress()
                return current
        except (ObservationDeadline, ObservationInterrupted):
            raise
        except TimeoutError:
            if until is None or time.monotonic() < until:
                raise
            observation_remaining()
            raise PackageWorkInProgress() from None
        if until is None:
            cutoff = OBSERVATION_DEADLINE.get()
            now = time.monotonic()
            budget = float("inf") if cutoff is None else cutoff - now
            until = now + max(0.0, min(PACKAGE_WORK_WAIT, budget - APT_REFRESH_TIMEOUT))
        pause = min(PACKAGE_WORK_POLL, until - time.monotonic())
        if pause <= 0:
            raise PackageWorkInProgress()
        time.sleep(pause)


def plan_current(*, reinstall: bool = False, deadline: float | None = None) -> dict:
    """Read-only package proposal; it grants no replacement of pending work."""
    with observation_budget(deadline):
        before = settled_packages(reinstall=reinstall)
        required = REPAIR_REQUIRED if reinstall else REQUIRED
        installed = all(before.get(k, [None, None])[1] == "installed" for k in required)
        old = [k for k in LEGACY if before.get(k, [None, None])[1] == "installed"]
        install: dict[str, str] = {}
        remove = []
        archives: dict[str, dict] = {}
        if reinstall or not installed or old:
            with apt_indexes() as options:
                simulated = run(
                    [
                        "apt-get",
                        *options,
                        "-s",
                        "--no-install-recommends",
                        *(["--reinstall"] if reinstall else []),
                        "install",
                        *required,
                        *(k + "-" for k in old),
                    ]
                )
                for line in simulated.splitlines():
                    if line.startswith("Inst "):
                        match = re.match(r"Inst ([A-Za-z0-9:+.-]+)(?: \[[^]]+\])? \(([^ ]+)", line)
                        if match is None:
                            raise RuntimeError("package closure cannot be parsed")
                        install[match[1]] = match[2]
                    elif line.startswith("Remv "):
                        name = line.split()[1]
                        if name not in LEGACY:
                            raise RuntimeError("runtime closure removes an unrelated package")
                        remove.append(name)
                for name, version in sorted(install.items()):
                    output = run(
                        ["apt-get", *options, "--print-uris", "download", name + "=" + version]
                    )
                    rows = [
                        shlex.split(line) for line in output.splitlines() if line.startswith("'")
                    ]
                    if len(rows) != 1 or len(rows[0]) != 4:
                        raise RuntimeError("exact package archive is unavailable")
                    _uri, filename, size, _legacy_checksum = rows[0]
                    # apt-get --print-uris advertises an MD5 compatibility field. Pin the
                    # SHA256 from the same exact authenticated APT package record.
                    records = run(["apt-cache", *options, "show", name + "=" + version])
                    hashes = set()
                    for paragraph in records.strip().split("\n\n"):
                        fields = dict(
                            line.split(": ", 1)
                            for line in paragraph.splitlines()
                            if ": " in line and not line.startswith(" ")
                        )
                        if (
                            fields.get("Package") == name.split(":")[0]
                            and fields.get("Version") == version
                            and fields.get("Size") == size
                            and "Filename" in fields
                        ):
                            hashes.add(fields.get("SHA256", ""))
                    if (
                        Path(filename).name != filename
                        or not filename.endswith(".deb")
                        or len(hashes) != 1
                        or not all(re.fullmatch(r"[a-f0-9]{64}", h) for h in hashes)
                    ):
                        raise RuntimeError("package archive lacks an unambiguous approved SHA256")
                    checksum = hashes.pop()
                    archives[filename] = {
                        "package": name,
                        "version": version,
                        "size": int(size),
                        "sha256": checksum,
                    }
        if reinstall:
            if not set(required).issubset(install):
                raise RuntimeError("Repair did not resolve the complete managed runtime")
            incomplete = {
                name
                for name, (_version, status) in before.items()
                if status not in {"installed", "config-files", "not-installed"}
            }
            if not incomplete.issubset(set(install) | set(remove)):
                raise RuntimeError("Unrelated incomplete OS package work requires reconciliation")
        desired = {k: before[k] for k in required if k in before}
        desired.update({k: [v, "installed"] for k, v in install.items()})
        policy = {} if reinstall else unit_policy()
        if not reinstall and any(
            v.get("UnitFileState") in {"masked", "masked-runtime"} for v in policy.values()
        ):
            raise RuntimeError("operator service masks inhibit runtime migration")
        return {
            "unit_policy": policy,
            "startup_policy": policy_snapshot(),
            "schema": SCHEMA,
            "before": {k: before.get(k) for k in sorted(set(desired) | set(remove))},
            "install": install,
            "remove": sorted(remove),
            "archives": archives,
            "desired": desired,
        }


def validate_plan(approved: dict) -> None:
    if (
        not isinstance(approved, dict)
        or set(approved)
        != {
            "schema",
            "before",
            "install",
            "remove",
            "archives",
            "desired",
            "unit_policy",
            "startup_policy",
        }
        or approved["schema"] != SCHEMA
        or not set(approved["remove"]).issubset(LEGACY)
        or not all(
            isinstance(approved[k], dict)
            for k in ("before", "install", "archives", "desired", "unit_policy")
        )
    ):
        raise RuntimeError("runtime plan schema is invalid")
    policy = approved["startup_policy"]
    if policy is not None and not (
        isinstance(policy, dict)
        and set(policy) == {"sha256", "mode"}
        and isinstance(policy["sha256"], str)
        and re.fullmatch(r"[a-f0-9]{64}", policy["sha256"])
        and type(policy["mode"]) is int
        and 0 <= policy["mode"] <= 0o7777
        and not policy["mode"] & 0o022
    ):
        raise RuntimeError("runtime startup policy identity is invalid; rerun apply --repair")
    selected = {}
    for name, item in approved["archives"].items():
        if (
            not isinstance(name, str)
            or Path(name).name != name
            or not name.endswith(".deb")
            or not isinstance(item, dict)
            or set(item) != {"package", "version", "size", "sha256"}
            or type(item["size"]) is not int
            or item["size"] <= 0
            or not re.fullmatch(r"[a-f0-9]{64}", item["sha256"])
            or item["package"] in selected
        ):
            raise RuntimeError("runtime archive identity is invalid")
        selected[item["package"]] = item["version"]
    if selected != approved["install"] or not set(REQUIRED).issubset(approved["desired"]):
        raise RuntimeError("runtime closure is incomplete")


def verify_staged(approved: dict, *, root: Path | None = None) -> Path:
    validate_plan(approved)
    directory = (root or ROOT) / digest(approved)
    for name, item in approved["archives"].items():
        observation_remaining()
        path = directory / name
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size != item["size"]:
                raise RuntimeError("staged runtime archive identity changed")
            checksum = hashlib.sha256()
            while chunk := stream.read(1024 * 1024):
                observation_remaining()
                checksum.update(chunk)
            if checksum.hexdigest() != item["sha256"]:
                raise RuntimeError("staged runtime archive identity changed")
            os.fsync(stream.fileno())
            observation_remaining()
    return directory


def stage(approved: dict, *, root: Path | None = None, deadline: float | None = None) -> Path:
    with observation_budget(deadline):
        validate_plan(approved)
        staging_root = root or ROOT
        directory = staging_root / digest(approved)
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        missing = [
            item for name, item in approved["archives"].items() if not (directory / name).exists()
        ]
        if missing:
            if (staging_root / "inhibited").exists():
                raise RuntimeError("inhibited operation has lost its staged archive")
            with apt_indexes() as options:
                for item in missing:
                    run(
                        ["apt-get", *options, "download", item["package"] + "=" + item["version"]],
                        timeout=120,
                        cwd=directory,
                    )
        verify_staged(approved, root=staging_root)
        write(directory / "plan.json", json.dumps(approved, sort_keys=True).encode())
        return directory


def stage_payload(manifest: dict, payload: dict, *, deadline: float | None = None) -> dict:
    with observation_budget(deadline):
        directory = stage(manifest["runtime_plan"]) / "payload"
        items = {manifest["wheel_name"]: manifest["wheel_sha256"], **manifest["dependency_wheels"]}
        supplied = {manifest["wheel_name"]: payload.get("wheel")}
        dependencies = payload.get("dependency_wheels", {})
        if isinstance(dependencies, list):
            dependencies = {item["name"]: item["content"] for item in dependencies}
        supplied.update(dependencies)
        for name, expected in items.items():
            path = directory / name
            if path.parent != directory or not name.endswith(".whl"):
                raise RuntimeError("invalid staged product filename")
            if supplied.get(name) is not None:
                encoded = supplied[name]
                assert encoded is not None
                raw = base64.b64decode(encoded, validate=True)
                if hashlib.sha256(raw).hexdigest() != expected:
                    raise RuntimeError("staged product artifact changed")
                write(path, raw)
            if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                raise RuntimeError("staged product artifact is missing or changed")
        write(directory / "manifest.json", json.dumps(manifest, sort_keys=True).encode())
        if "ordinary_assets" in manifest:
            if PYTHON_PREPARE is None:
                raise RuntimeError("HA package checkpoint owner is unavailable")
            PYTHON_PREPARE(manifest, directory)
        return {"manifest": digest(manifest), "runtime_plan": digest(manifest["runtime_plan"])}


def pending(parent: str | None = None) -> dict | None:
    value = state()
    if value is None:
        return None
    parent_pending = parent is not None and value["manifest"].get("ha_parent") == parent
    if value["phase"] == "complete" and not parent_pending:
        try:
            journal = json.loads(Path("/var/lib/nebius-vpngw/ordinary/operation.json").read_text())
        except FileNotFoundError:
            return None
        if journal.get("state") == "complete" or journal.get("id") != value["operation"]:
            return None
    return {"operation": value["operation"], "manifest": value["manifest"], "phase": value["phase"]}


def corrective_policy(previous: dict, approved: dict) -> dict | None:
    """Carry the original operator policy through an unfinished HA activation."""
    if previous["phase"] == "complete":
        policy = policy_payload()
        if policy_identity(policy) != approved["startup_policy"]:
            raise RuntimeError("corrective package startup policy changed")
        return policy
    policy = previous["policy"]
    original_policy = policy_identity(policy)
    transaction_policy = {"sha256": hashlib.sha256(POLICY_BYTES).hexdigest(), "mode": 0o755}
    if approved["startup_policy"] not in (original_policy, transaction_policy):
        raise RuntimeError("corrective package startup policy changed")
    current = startup_states(approved)
    for name, expected in startup_states(previous["plan"]).items():
        if name in {"strongswan-starter.service", "strongswan-swanctl.service"}:
            continue
        if expected in {"enabled", "enabled-runtime", "disabled"} and current.get(name) != expected:
            raise RuntimeError("corrective operator boot policy changed")
    return policy


def begin(
    approved: dict, operation: str, manifest: dict, *, superseded_sha256: str | None = None
) -> None:
    existing = state()
    retirement = manifest.get("asset_retirement", {"predecessor": None, "removals": {}})
    superseded = None
    if superseded_sha256 is not None and (existing is None or existing["operation"] != operation):
        # Only the guarded handoff owner supplies this after archiving the exact
        # completed package history and persisting its new child reservation.
        if not (
            existing is not None
            and existing["phase"] in {"installed", "activating", "complete"}
            and digest(existing) == superseded_sha256
            and re.fullmatch(r"[a-f0-9]{64}", existing["manifest"].get("ha_parent", ""))
            and re.fullmatch(r"[a-f0-9]{64}", manifest.get("ha_parent", ""))
            and manifest["ha_parent"] != existing["manifest"]["ha_parent"]
        ):
            raise RuntimeError("corrective runtime predecessor differs")
        verify_packages(existing["plan"])
        superseded = existing
        existing = None
    if (superseded is not None or retirement["removals"]) and (
        existing is None or existing["operation"] != operation
    ):
        unbound = {key: value for key, value in manifest.items() if key != "asset_retirement"}
        if retirement != asset_retirement(
            unbound,
            superseded if superseded is not None else completed_asset_predecessor(),
            superseded_sha256=superseded_sha256 if superseded is not None else None,
        ):
            raise RuntimeError("asset_retirement_unproven")
        verify_asset_retirement(retirement)
    if existing is not None and (
        existing["phase"] != "complete" or existing["operation"] == operation
    ):
        if (
            existing["plan"] != approved
            or existing["manifest"] != manifest
            or existing["operation"] != operation
        ):
            raise RuntimeError("interrupted runtime transaction differs from approved artifact")
        return
    if not re.fullmatch(r"[a-f0-9]{32}", operation):
        raise RuntimeError("invalid runtime operation identity")
    current = packages()
    if {k: current.get(k) for k in approved["before"]} != approved["before"]:
        raise RuntimeError("runtime package predecessor changed")
    current_policy = policy_payload()
    if (
        policy_identity(current_policy) != approved["startup_policy"]
        or unit_policy() != approved["unit_policy"]
    ):
        raise RuntimeError("runtime startup policy predecessor changed")
    if any(value in {"masked", "masked-runtime"} for value in startup_states(approved).values()):
        # Publishing a canonical unit must never replace an operator /dev/null
        # mask. Stop before inhibition or package effects; maintenance remains.
        raise RuntimeError("operator service masks inhibit runtime migration")
    verify_staged(approved)
    policy = (
        current_policy
        if superseded is None or superseded["phase"] == "complete"
        else corrective_policy(superseded, approved)
    )
    value = {
        "schema": SCHEMA,
        "operation": operation,
        "plan": approved,
        "plan_digest": digest(approved),
        "manifest": manifest,
        "phase": "prepared",
        "policy": policy,
    }
    save(value)


def inhibit() -> None:
    value = state()
    if value is None:
        raise RuntimeError("runtime transaction has no approval")
    if CHECK is None:
        raise RuntimeError("runtime inhibition requires a canonical operation owner")
    CHECK()
    current_policy = policy_snapshot()
    transaction_policy = {"sha256": hashlib.sha256(POLICY_BYTES).hexdigest(), "mode": 0o755}
    if current_policy not in (policy_identity(value["policy"]), transaction_policy):
        raise RuntimeError("package startup policy changed")
    # Persist intent first. A crash while publishing any subset remains resumable.
    # Re-publishing the fence must retain an interrupted package subphase.
    # Other phases lose activation authority before startup policy is changed.
    if value["phase"] != "packages":
        value["phase"] = "inhibited"
    save(value)
    source = Path(__file__).read_bytes() if "_SOURCE" not in globals() else globals()["_SOURCE"]
    write(
        ROOT / "startup.py",
        source
        + b"\nif __name__ == '__main__':\n    raise SystemExit(0 if startup_allowed() else 1)\n",
    )
    for unit in UNITS:
        if unit.endswith(".timer"):
            content = (
                "[Unit]\nConditionPathExists=!/var/lib/nebius-vpngw/runtime-migration/inhibited\n"
            )
        else:
            content = "[Service]\nExecCondition=/usr/bin/python3 -B /var/lib/nebius-vpngw/runtime-migration/startup.py\n"
        path = Path("/etc/systemd/system") / (unit + ".d") / "20-runtime-admission.conf"
        if path.exists() and path.read_bytes() != content.encode():
            raise RuntimeError("runtime startup admission conflicts with existing policy")
        write(path, content.encode(), 0o644)
    write(ROOT / "inhibited", b"inhibited\n")
    write(POLICY, POLICY_BYTES, 0o755)
    run(["systemctl", "daemon-reload"])


def startup_allowed() -> bool:
    try:
        if not (ROOT / "inhibited").exists():
            return True
        value = state()
        token = json.loads(TOKEN.read_text())
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        if value is None or token["operation"] != value["operation"] or token["boot"] != boot:
            return False
        if token.get("ha_lock") is not None:
            lock = json.loads(Path("/var/lib/nebius-vpngw/vm-ha/apply.lock").read_text())
            guard = json.loads(Path("/var/lib/nebius-vpngw/vm-ha/guard.json").read_text())
            return (
                lock == token["ha_lock"]
                and guard.get("guard_boot_id") == boot
                and guard.get("data_plane_mode") in {"blocked", "passive"}
                and Path("/proc/sys/net/ipv4/ip_forward").read_text().strip() == "0"
                and Path("/etc/nebius-vpngw/vm-ha-enabled").exists()
                and value["phase"] == "activating"
            )
        fields = Path(f"/proc/{token['pid']}/stat").read_text().rsplit(")", 1)[1].split()
        return fields[19] == token["start"] and value["phase"] == "activating"
    except (OSError, ValueError, KeyError, IndexError):
        return False


def verify_inhibited() -> None:
    if (
        not (ROOT / "inhibited").exists()
        or POLICY.read_bytes() != POLICY_BYTES
        or startup_allowed()
    ):
        raise RuntimeError("package starts are not inhibited")
    expected = [
        "/usr/bin/python3",
        "/usr/bin/python3 -B /var/lib/nebius-vpngw/runtime-migration/startup.py",
        "no",
    ]
    for unit in UNITS:
        if unit.endswith(".timer"):
            continue
        policy = command_policy(
            run(
                [
                    "systemctl",
                    "show",
                    "--all",
                    unit,
                    "--property=LoadState",
                    "--property=ExecCondition",
                ]
            )
        )
        if policy.get("LoadState") != "not-found" and expected not in policy.get(
            "ExecCondition", []
        ):
            raise RuntimeError("effective service startup inhibition is missing")


def verify_package_progress(approved: dict, current: dict) -> None:
    """Admit only native predecessor/target versions and recoverable dpkg states."""
    for name in set(approved["desired"]) | set(approved["remove"]):
        observed = current.get(name)
        versions = {
            item[0]
            for item in (approved["before"].get(name), approved["desired"].get(name))
            if item is not None
        }
        if observed is not None and (
            observed[0] not in versions
            or observed[1]
            not in {
                "not-installed",
                "config-files",
                "half-installed",
                "unpacked",
                "half-configured",
                "triggers-awaited",
                "triggers-pending",
                "installed",
            }
        ):
            raise RuntimeError("runtime package changed outside the approved closure")


def install() -> None:
    value = state()
    if value is None or not (ROOT / "inhibited").exists():
        raise RuntimeError("runtime package replacement is not inhibited")
    approved = value["plan"]
    if COMMAND is None or CHECK is None:
        raise RuntimeError("package effects require the canonical operation owner")
    CHECK()
    verify_inhibited()
    directory = verify_staged(approved)
    current = packages()
    # The database, not the last stdout or a lost SSH reply, selects remaining
    # work. A half-installed archive must be unpacked again; an unpacked exact
    # version only needs configuration. Never resolve a new closure here.
    verify_package_progress(approved, current)

    def phase(name: str) -> None:
        CHECK()
        value["phase"] = "packages"
        value["package_step"] = name
        save(value)

    remove = [
        name
        for name in approved["remove"]
        if current.get(name, [None, None])[1] not in {None, "not-installed", "config-files"}
    ]
    if remove:
        phase("remove")
        run(["dpkg", "--remove", *remove], timeout=120)
    unpack = [
        name
        for name, item in approved["archives"].items()
        if current.get(item["package"], [None, None])[0] != item["version"]
        or current.get(item["package"], [None, None])[1]
        not in {"installed", "unpacked", "half-configured", "triggers-awaited", "triggers-pending"}
    ]
    if unpack:
        phase("unpack")
        run(
            [
                "dpkg",
                "--unpack",
                "--force-confold",
                *(str(directory / name) for name in unpack),
            ],
            timeout=120,
        )
    current = packages()
    configure = [
        name for name, desired in approved["desired"].items() if current.get(name) != desired
    ]
    if configure:
        phase("configure")
        run(["dpkg", "--configure", "--force-confold", *configure], timeout=120)
    phase("verify")
    verify_packages(approved)
    run(["systemctl", "daemon-reload"])
    verify_inhibited()
    preserve_unit_policy(approved)
    value["phase"] = "installed"
    value.pop("package_step", None)
    save(value)


def verify_packages(approved: dict) -> None:
    current = packages()
    if any(current.get(k) != value for k, value in approved["desired"].items()) or any(
        current.get(k, [None, None])[1] not in {None, "config-files", "not-installed"}
        for k in approved["remove"]
    ):
        raise RuntimeError("runtime package postconditions are incomplete")


def activate() -> None:
    value = state()
    if value is None:
        raise RuntimeError("runtime activation has no approved operation")
    verify_packages(value["plan"])
    value["phase"] = "activating"
    save(value)
    fields = Path(f"/proc/{os.getpid()}/stat").read_text().rsplit(")", 1)[1].split()
    write(
        TOKEN,
        json.dumps(
            {
                "operation": value["operation"],
                "pid": os.getpid(),
                "start": fields[19],
                "boot": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
            }
        ).encode(),
    )


def activate_ha(expected: dict) -> None:
    """Hand startup admission to the existing exact locked HA activation."""
    value = state()
    if value is None or value["phase"] == "complete":
        return
    root = Path("/var/lib/nebius-vpngw/vm-ha")
    lock = json.loads((root / "apply.lock").read_text())
    guard = json.loads((root / "guard.json").read_text())
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    if (
        any(
            lock.get(k) != expected[k]
            for k in ("cluster_id", "node_id", "generation_id", "operation_id")
        )
        or guard.get("guard_boot_id") != boot
        or guard.get("data_plane_mode") not in {"blocked", "passive"}
        or Path("/proc/sys/net/ipv4/ip_forward").read_text().strip() != "0"
        or not Path("/etc/nebius-vpngw/vm-ha-enabled").exists()
    ):
        raise RuntimeError("HA runtime activation authority is unproven")
    verify_packages(value["plan"])
    value["phase"] = "activating"
    save(value)
    write(
        TOKEN, json.dumps({"operation": value["operation"], "boot": boot, "ha_lock": lock}).encode()
    )


def release() -> None:
    value = state()
    if value is not None and value["phase"] == "complete":
        return
    if value is None or not native()["ready"]:
        raise RuntimeError("runtime native verification has not completed")
    verify_packages(value["plan"])
    value["phase"] = "releasing"
    save(value)
    previous = value["policy"]
    transaction_policy = {"sha256": hashlib.sha256(POLICY_BYTES).hexdigest(), "mode": 0o755}
    if policy_snapshot() not in (transaction_policy, policy_identity(previous)):
        raise RuntimeError("package startup policy changed during migration")
    if previous is None:
        unlink(POLICY)
    else:
        write(POLICY, base64.b64decode(previous["content"], validate=True), previous["mode"])
    unlink(ROOT / "inhibited")
    unlink(TOKEN)
    value["phase"] = "complete"
    save(value)


def streamed_bootstrap() -> str:
    source = base64.b64encode(Path(__file__).read_bytes()).decode()
    return (
        "import base64,sys,types;_m=types.ModuleType('_vpngw_runtime_migration');"
        "sys.modules[_m.__name__]=_m;"
        f"_m._SOURCE=base64.b64decode({source!r});"
        "exec(compile(_m._SOURCE,'<runtime-migration>','exec'),_m.__dict__);\n"
    )
