"""Durable record of a runtime auth key that must be revoked after rotation.

Rotation is the response to an exposed key. The new key is cached before the old
one is revoked, so an interrupt between the two steps would leave the old key
valid with nothing remembering it. Its ID is therefore written down first and
revoked on a later run if the first attempt did not finish.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from .atomic_files import _write_text_atomic

_PENDING_REVOCATION_FILE = "pending-key-revocation"


def _pending(cache_dir: Path) -> list[str]:
    try:
        text = (cache_dir / _PENDING_REVOCATION_FILE).read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    return list(dict.fromkeys(line.strip() for line in text.splitlines() if line.strip()))


def _store(cache_dir: Path, key_ids: list[str]) -> None:
    path = cache_dir / _PENDING_REVOCATION_FILE
    if key_ids:
        _write_text_atomic(path, "\n".join(key_ids) + "\n", file_mode=0o600)
    else:
        path.unlink(missing_ok=True)


def record_runtime_auth_key_revocation(cache_dir: Path, key_id: str) -> None:
    """Remember ``key_id`` until it has been revoked, keeping any earlier record."""
    _store(cache_dir, list(dict.fromkeys([*_pending(cache_dir), key_id.strip()])))


def revoke_recorded_runtime_auth_key(
    cache_dir: Path,
    revoke: Callable[[str], None],
    *,
    required: bool = True,
    current_key_id: str = "",
) -> bool:
    """Revoke every recorded key; return whether nothing is left pending.

    With ``required=False`` a failed attempt keeps the record for the next run
    instead of raising, so an unrelated command is not blocked while offline.
    """
    remaining = _pending(cache_dir)
    for key_id in list(remaining):
        if key_id == current_key_id:
            # The rotation stopped before the new key was cached, so this key is still
            # the one in use. Revoking it now would cut off this project's access.
            continue
        try:
            revoke(key_id)
        except Exception as exc:
            if not required:
                continue
            _store(cache_dir, remaining)
            raise RuntimeError(
                "Runtime auth was rotated, but the previous authorized key "
                f"{key_id} could not be revoked and may still authenticate. "
                "Run the command again, or delete it in Nebius IAM."
            ) from exc
        remaining.remove(key_id)
    _store(cache_dir, remaining)
    return not remaining
