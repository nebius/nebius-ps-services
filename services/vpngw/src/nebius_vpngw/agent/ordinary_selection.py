"""Ordinary authority adapter for the shared selector, inside the existing agent."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

import yaml

from .. import ordinary_operations as operations
from ..ha_tunnel_policy import PREFERENCE_CAPABILITY, PREFERENCE_VERBS, named_bgp_failover
from .local_commands import CURRENT, CommandBudget, run
from .vm_ha import tunnel_preference as preference
from .vm_ha.runtime import CommandResult
from .vm_ha.store import atomic_write_json
from .vm_ha.tunnel_requests import tunnel_status
from .vm_ha.tunnel_runtime import NativeTunnelEffects
from .vm_ha.tunnels import (
    EXCLUSIVE_BGP_CAPABILITY,
    STATE_NAME,
    OrdinaryAuthority,
    TunnelController,
    effective_config,
    read_state,
)

CONFIG = Path("/etc/nebius-vpngw/config-resolved.yaml")
STATE_DIR = Path("/var/lib/nebius-vpngw/ordinary")


def authority(cfg: dict, boot: str) -> OrdinaryAuthority:
    configured = {key: value for key, value in cfg.items() if not key.startswith("_")}
    if configured.get("vm_ha") is not None:
        raise ValueError("Ordinary selection cannot acquire HA authority")
    return OrdinaryAuthority(boot, operations.digest(configured))


def effective(cfg: dict, state_dir: Path | None = None) -> dict:
    path = (state_dir or STATE_DIR) / STATE_NAME
    if not path.exists():
        return cfg
    bound = authority(cfg, operations.BOOT.read_text().strip())
    return effective_config(cfg, read_state(path), bound, path.parent)


class PendingSelection(RuntimeError):
    """The agent must resume selection before it can reconcile configuration."""


def require_quiescent(cfg: dict, state_dir: Path | None = None) -> None:
    path = (state_dir or STATE_DIR) / STATE_NAME
    if not path.exists():
        return
    state = read_state(path)
    current = authority(cfg, operations.BOOT.read_text().strip())
    record = preference.read_preference(path.parent)
    if record["authority"] == asdict(current) and preference.pending(record):
        raise PendingSelection("ordinary BGP preference outstanding, wait for agent convergence")
    op = state["operation"]
    if state["authority"] == asdict(current) and op and op["phase"] not in {"failed", "succeeded"}:
        raise PendingSelection("ordinary tunnel operation outstanding; wait for agent convergence")


def _service_features(boot: str, invocation: str, pid: str) -> dict[str, Any]:
    return {
        "boot_id": boot,
        "invocation_id": invocation,
        "pid": pid,
        "features": [EXCLUSIVE_BGP_CAPABILITY, PREFERENCE_CAPABILITY],
    }


def _require_running_selector(path: Path, boot: str) -> None:
    result = operations.bounded(
        [
            "systemctl",
            "show",
            "nebius-vpngw-agent.service",
            "--property=MainPID,InvocationID,ActiveState",
        ],
        timeout=3,
    )
    fields = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    pid, invocation = fields.get("MainPID", ""), fields.get("InvocationID", "")
    try:
        published = json.loads(path.read_text())
    except (OSError, ValueError):
        published = None
    if (
        result.returncode
        or fields.get("ActiveState") != "active"
        or not re.fullmatch(r"[1-9][0-9]*", pid)
        or not re.fullmatch(r"[a-f0-9]{32}", invocation)
        or published != _service_features(boot, invocation, pid)
    ):
        raise RuntimeError("running ordinary agent capability unavailable")


class OrdinarySelectionRuntime:
    def __init__(self, config_path: Path = CONFIG, state_dir: Path = STATE_DIR) -> None:
        self.config_path, self.state_dir = config_path, state_dir
        self._published = False
        self.preferred_observations: dict[str, Any] = {}
        self.proven_operation: tuple[dict | None, dict | None] | None = None
        self.bgp_confirmation_gap = True

    def step(self, request: dict | None = None) -> dict | None:
        previous_gap = self.bgp_confirmation_gap
        if request is None:
            self.bgp_confirmation_gap = True
        if not self.config_path.exists():
            return None
        # This is the guest operation/routing lock used by apply and streamed
        # historical helpers, not a workstation-only mutex.
        # A user request can arrive during a healthy periodic routing pass.
        # Keep background ticks nonblocking and re-read authority after admission.
        lock = (
            operations.mutation_lock(deadline=time.monotonic() + 10)
            if request is not None
            else operations.mutation_lock()
        )
        with lock:
            raw = self.config_path.read_bytes()
            cfg = yaml.safe_load(raw)
            if not isinstance(cfg, dict) or cfg.get("vm_ha") is not None:
                return None
            bound = authority(cfg, operations.BOOT.read_text().strip())
            if (
                request is not None
                and request.get("config_sha256") != hashlib.sha256(raw).hexdigest()
            ):
                raise RuntimeError("ordinary tunnel request configuration changed")
            self.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)

            marker = self.state_dir / "running-tunnel-capabilities.json"
            if request is None:
                invocation = os.environ.get("INVOCATION_ID", "")
                if not self._published and re.fullmatch(r"[a-f0-9]{32}", invocation):
                    atomic_write_json(
                        marker, _service_features(bound.boot_id, invocation, str(os.getpid()))
                    )
                    self._published = True
            elif request["verb"] in PREFERENCE_VERBS or named_bgp_failover(
                cfg, request["verb"], request.get("target")
            ):
                _require_running_selector(marker, bound.boot_id)

            def revalidate(expected: OrdinaryAuthority) -> bool:
                operations.require_idle()
                return (
                    expected == bound
                    and self.config_path.read_bytes() == raw
                    and operations.BOOT.read_text().strip() == bound.boot_id
                )

            def command(argv, timeout):
                value = run(argv, capture_output=True, text=True, timeout=timeout)
                return CommandResult(value.returncode, value.stdout)

            from .ordinary import destination_protection

            protection = destination_protection(cfg, state_dir=self.state_dir)

            def active(expected: OrdinaryAuthority) -> bool:
                return revalidate(expected) and protection.ready()

            effects = NativeTunnelEffects(
                cfg,
                self.state_dir,
                revalidate,
                active_revalidate=active,
                command_runner=command,
                routing_lock_held=True,
            )
            selector = TunnelController(
                cfg,
                self.state_dir / STATE_NAME,
                effects,
                preferred_probe=effects.probe_preferred,
                preferred_observations=self.preferred_observations,
            )
            token = CURRENT.set(CommandBudget(time.monotonic() + 10))
            try:
                if request is not None:
                    selector.request(request["verb"], request.get("target"), bound, time.time())
                    return tunnel_status(self.state_dir)
                else:
                    if not revalidate(bound):
                        return selector.state
                    if not protection.ready():
                        protection.install()
                    selector.bgp_confirmation_gap = previous_gap
                    selector.tick(bound, time.time())
                    self.bgp_confirmation_gap = selector.bgp_confirmation_gap
                after = (selector.preference.record["operation"], selector.state["operation"])
                if (
                    request is None
                    and any(after)
                    and all(not op or op["phase"] in {"succeeded", "failed"} for op in after)
                    and after != self.proven_operation
                ):
                    self._refresh_proof(cfg, raw, selector, bound)
                    self.proven_operation = after
                return selector.state
            finally:
                CURRENT.reset(token)

    def _refresh_proof(self, cfg, raw, selector, bound) -> None:
        from . import ordinary

        # Native selection changes the expected loaded policy. Refresh only a
        # proof whose package/configuration/boot binding is still exact; preserve
        # route-retirement authority and the ordinary apply journal unchanged.
        try:
            saved = json.loads(ordinary.PROOF.read_text())
            if saved.get("binding") != ordinary.binding(raw):
                return
            observed = ordinary.observe_local(
                effective_config(cfg, selector.state, bound, self.state_dir)
            )
            if (
                self.config_path.read_bytes() != raw
                or operations.BOOT.read_text().strip() != bound.boot_id
            ):
                raise RuntimeError("ordinary selection proof authority changed")
            saved["runtime"] = observed
            atomic_write_json(ordinary.PROOF, saved)
        except (FileNotFoundError, ValueError):
            return


def action(encoded: str | None) -> int:
    """A request persists intent only; the running ordinary agent owns effects."""
    try:
        if encoded is None:
            # Fit lock admission plus the service probe inside the CLI's 10s
            # observation timeout. Periodic writers remain nonblocking.
            with operations.mutation_lock(deadline=time.monotonic() + 5):
                cfg = yaml.safe_load(CONFIG.read_bytes())
                current = authority(cfg, operations.BOOT.read_text().strip())
                value = tunnel_status(STATE_DIR)
                if value["authority"] != asdict(current):
                    raise RuntimeError("ordinary tunnel status authority changed")
        else:
            if len(encoded) > 8192:
                raise ValueError("request too large")
            request = json.loads(base64.b64decode(encoded, validate=True))
            if not isinstance(request, dict) or set(request) != {"verb", "target", "config_sha256"}:
                raise ValueError("request malformed")
            if request["target"] is not None and not isinstance(request["target"], str):
                raise ValueError("target malformed")
            result = operations.bounded(
                ["systemctl", "is-active", "nebius-vpngw-agent.service"],
                timeout=3,
            )
            if result.returncode or result.stdout.strip() != "active":
                raise RuntimeError("agent unavailable")
            observed = OrdinarySelectionRuntime().step(request)
            if observed is None:
                raise RuntimeError("ordinary configuration unavailable")
            value = observed
        if encoded is None:
            running = operations.bounded(
                ["systemctl", "is-active", "nebius-vpngw-agent.service"],
                timeout=3,
            )
            if running.returncode or running.stdout.strip() != "active":
                raise RuntimeError("ordinary agent unavailable")
        print(json.dumps(value, sort_keys=True))
        return 0
    except (OSError, RuntimeError, ValueError, KeyError, TypeError):
        print(json.dumps({"error": "ordinary-tunnel-authority-or-request-unavailable"}))
        return 1
