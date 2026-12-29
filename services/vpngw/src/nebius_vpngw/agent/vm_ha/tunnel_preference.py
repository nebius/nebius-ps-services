"""BGP ranking intent, independent of the v1 exclusive selection record."""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ...ha_tunnel_policy import (
    HA_PREFERENCE_VERIFY_SECONDS,
    ConnectionPolicy,
    preference_connection,
)
from .store import CorruptStateError, _envelope, _unwrap, atomic_write_json

if TYPE_CHECKING:
    from .tunnels import AuthorityT, TunnelAuthority, TunnelEffects

NAME = "tunnel-preference.json"
SCHEMA = "nebius-vpngw/bgp-preference-v1"
RESTORING = {"restore", "verify-restore"}
TERMINAL = {"succeeded", "failed"}


def _valid_operation(op: dict, committed: dict) -> bool:
    if set(op) != {
        "id",
        "connection",
        "verb",
        "target",
        "previous",
        "phase",
        "deadline",
        "successes",
        "result",
    }:
        return False
    name, phase, target = op["connection"], op["phase"], op["target"]
    result = {"succeeded": "verified", "failed": "previous-policy-restored"}.get(
        phase, "outstanding"
    )
    return (
        isinstance(name, str)
        and bool(name)
        and isinstance(op["id"], str)
        and bool(re.fullmatch("[0-9a-f]{64}", op["id"]))
        and (
            (op["verb"] == "reset" and target is None)
            or (op["verb"] == "prefer" and isinstance(target, str) and bool(target))
        )
        and (op["previous"] is None or isinstance(op["previous"], str) and bool(op["previous"]))
        and committed.get(name) == (target if phase == "succeeded" else op["previous"])
        and phase in {"activate", "verify", *RESTORING, *TERMINAL}
        and type(op["successes"]) is int
        and op["successes"]
        in ((2,) if phase in TERMINAL else (0, 1) if phase.startswith("verify") else (0,))
        and type(op["deadline"]) in {int, float}
        and math.isfinite(op["deadline"])
        and op["result"] == result
    )


def read_preference(directory: Path) -> dict[str, Any]:
    from .tunnels import _authority

    try:
        record = dict(_unwrap(json.loads((directory / NAME).read_text())))
        if (
            set(record) != {"schema", "authority", "committed", "operation"}
            or record["schema"] != SCHEMA
        ):
            raise ValueError
        authority = record["authority"]
        if not isinstance(authority, dict) or not isinstance(authority.get("generation"), str):
            raise ValueError
        if "boot_id" in authority and not isinstance(authority["boot_id"], str):
            raise ValueError
        _authority(authority)
        committed, op = record["committed"], record["operation"]
        if not isinstance(committed, dict) or any(
            not key or not isinstance(value, str) or not value for key, value in committed.items()
        ):
            raise ValueError
        if op is not None and (not isinstance(op, dict) or not _valid_operation(op, committed)):
            raise ValueError
        return record
    except FileNotFoundError:
        return {"schema": SCHEMA, "authority": None, "committed": {}, "operation": None}
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        raise CorruptStateError("BGP preference record is invalid") from None


def pending(record: dict) -> bool:
    op = record["operation"]
    return op is not None and op["phase"] not in TERMINAL


def _assign(values: dict, name: str, target: str | None) -> None:
    if target is None:
        values.pop(name, None)
    else:
        values[name] = target


def preferences(cfg: dict, record: dict, authority: TunnelAuthority) -> dict[str, str]:
    """All renderers use the same authority-bound phase, including after restart."""
    if record["authority"] != asdict(authority):
        return {}
    result = dict(record["committed"])
    op = record["operation"]
    if op is not None:
        policy = preference_connection(cfg, "reset", op["connection"])
        for path in (op["previous"], op["target"]):
            if path is not None and path not in {p.name for p in policy.paths}:
                raise CorruptStateError("BGP preference path is not on this connection")
    for name, target in result.items():
        if preference_connection(cfg, "prefer", target).name != name:
            raise CorruptStateError("BGP preference belongs to another connection")
    if pending(record) and op["phase"] not in RESTORING:
        _assign(result, op["connection"], op["target"])
    return result


def retry(record: dict, verb: str, policy: ConnectionPolicy, target: str | None) -> str:
    op = record["operation"]
    if (
        op["verb"] != verb
        or op["connection"] != policy.name
        or (verb == "prefer" and op["target"] != target)
    ):
        raise RuntimeError("another BGP preference operation is outstanding")
    return str(op["id"])


class PreferenceWriter:
    """Used only by the existing selector under its authority and writer lock."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.record = read_preference(directory)

    def _save(self) -> None:
        atomic_write_json(self.directory / NAME, _envelope(self.record))

    def retire(self) -> None:
        """A confirmed former owner may no longer keep or resume intent."""
        if self.record["operation"] or self.record["committed"]:
            self.record.update(committed={}, operation=None)
            self._save()

    def bind(self, cfg: dict, authority: TunnelAuthority) -> None:
        if self.record["authority"] is not None and self.record["authority"] != asdict(authority):
            self.retire()
        preferences(cfg, self.record, authority)

    def request(
        self,
        cfg: dict,
        selected: dict,
        verb: str,
        target: str | None,
        authority: AuthorityT,
        effects: TunnelEffects[AuthorityT],
        now: float,
        operation_id: str | None,
        deadline: float | None,
    ) -> str:
        from .tunnels import Health

        policy = preference_connection(cfg, verb, target)
        if policy.name in selected:
            raise RuntimeError(
                "release the exclusive override with failback before changing preference"
            )
        if pending(self.record):
            return retry(self.record, verb, policy, target)
        if not effects.active(authority):
            raise RuntimeError("BGP preference requires a forwarding gateway")
        desired = target if verb == "prefer" else None
        if not any(
            effects.candidate(policy, path.name, require_destinations=True) is Health.HEALTHY
            for path in policy.paths
            if desired is None or desired == path.name
        ):
            raise RuntimeError("encrypted BGP path and destination coverage are not proven")
        previous = self.record["committed"].get(policy.name)
        end = now + 29 if deadline is None else min(deadline, now + 29)
        if not math.isfinite(now) or now >= end or not effects.active(authority):
            raise RuntimeError("BGP preference authority or deadline expired")
        identity = operation_id or hashlib.sha256(uuid.uuid4().bytes).hexdigest()
        op = {
            "id": identity,
            "connection": policy.name,
            "verb": verb,
            "previous": previous,
            "target": desired,
            "deadline": end,
            "phase": "verify" if previous == desired else "activate",
            "successes": 0,
            "result": "outstanding",
        }
        if not _valid_operation(op, self.record["committed"]):
            raise ValueError("invalid preference operation")
        self.record.update(authority=asdict(authority), operation=op)
        self._save()
        return identity

    def advance(
        self,
        policy: ConnectionPolicy,
        authority: AuthorityT,
        effects: TunnelEffects[AuthorityT],
        now: float,
        gap: bool,
    ) -> None:
        from .tunnels import Authority, Health

        op = self.record["operation"]
        start = time.monotonic()

        def expired() -> bool:
            # Two fresh HA samples can span multiple cloud-backed controller
            # passes. Anchor the read-only allowance to the original cut-off.
            # Restart, retry, and delayed activation cannot move either bound.
            end = op["deadline"]
            if op["phase"] == "verify" and isinstance(authority, Authority):
                end += HA_PREFERENCE_VERIFY_SECONDS
            return now + (time.monotonic() - start) >= end

        if gap:
            op["successes"] = 0
        if not effects.active(authority):
            op["successes"] = 0
            self._save()
            return
        if expired() and op["phase"] not in RESTORING:
            op.update(phase="restore", successes=0)
            self._save()
        restoring = op["phase"] in RESTORING
        try:
            if op["phase"] in {"activate", "restore"}:
                # A restart can follow a completed load or an interrupted refresh.
                # Compare the installed policy and traffic before replaying it.
                if gap and effects.verify(policy, None) is Health.HEALTHY:
                    op.update(phase="verify-restore" if restoring else "verify", successes=0)
                    self._save()
                    return
                if (
                    not restoring
                    and op["target"] is not None
                    and (
                        effects.candidate(policy, op["target"], require_destinations=True)
                        is not Health.HEALTHY
                    )
                ):
                    return
                effects.activate(policy, None, authority)
                op.update(phase="verify-restore" if restoring else "verify", successes=0)
                self._save()
                return
            healthy = effects.verify(policy, None) is Health.HEALTHY
        except (RuntimeError, OSError):
            healthy = False
        healthy = healthy and effects.active(authority)
        op["successes"] = op["successes"] + 1 if healthy else 0
        if not restoring and expired():
            op.update(phase="restore", successes=0)
        elif op["successes"] == 2:
            if restoring:
                op.update(phase="failed", result="previous-policy-restored")
            else:
                _assign(self.record["committed"], policy.name, op["target"])
                op.update(phase="succeeded", result="verified")
        self._save()
