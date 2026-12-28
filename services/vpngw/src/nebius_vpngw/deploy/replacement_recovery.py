"""Portable HA package recovery state for the replacement journal."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path

from .activation_recovery import Recovery
from .replacement import HA_PACKAGE_HISTORY, Journal


class ReplacementRecovery(Recovery):
    """Persist the command allowance in the portable, writer-locked journal."""

    def __init__(self, journal: Journal) -> None:
        self.journal = journal
        self.tx = journal.state["transaction"]
        super().__init__(
            journal.root,
            execution=self.tx["plan"]["operation_id"][:32],
            authority=self.tx["approval"],
        )

    @classmethod
    def validate_history(cls, root: Path, tx: dict) -> None:
        history = tx["results"].get(HA_PACKAGE_HISTORY)
        if not isinstance(history, list) or not history:
            raise ValueError("Missing HA replacement recovery history")
        validator = Recovery(
            root, execution=tx["plan"]["operation_id"][:32], authority=tx["approval"]
        )
        previous: dict | None = None
        for record in history:
            try:
                validator._validate(record)
            except RuntimeError as error:
                raise ValueError("Invalid HA replacement recovery history") from error
            if not cls._extends(previous, record):
                raise ValueError("HA replacement repair history changed")
            previous = record

    @classmethod
    def _extends(cls, old: dict | None, new: dict) -> bool:
        """Only one transition from the recovery state machine per snapshot."""
        if old is None:
            return not new["initial"] and not new["attempts"]
        before, after = old["attempts"], new["attempts"]
        initial, updated = old["initial"], new["initial"]
        if before == after:
            changes = [
                key
                for key in initial.keys() | updated.keys()
                if initial.get(key) != updated.get(key)
            ]
            return not changes or (
                len(changes) == 1
                and (initial.get(changes[0]), updated.get(changes[0])) in cls.INITIAL_TRANSITIONS
            )
        if initial != updated or not after:
            return False
        latest = after[-1]
        if after[:-1] == before:
            return latest["state"] == "reserved" and not latest["cleaned"]
        if not before or before[:-1] != after[:-1]:
            return False
        last = before[-1]
        if latest == dict(last, cleaned=True):
            return last["state"] in {"verified", "failed"}
        return latest == dict(last, state=latest["state"]) and latest[
            "state"
        ] in cls.TRANSITIONS.get(last["state"], set())

    def read(self) -> dict | None:
        if self.journal.state["transaction"] is not self.tx:
            raise RuntimeError("Replacement recovery transaction changed")
        history = self.tx["results"].get(HA_PACKAGE_HISTORY)
        if history is None:
            return None
        if not isinstance(history, list) or not history:
            raise RuntimeError("Invalid replacement recovery history")
        return deepcopy(self._validate(history[-1]))

    def _save(self, expected: dict | None, value: dict) -> None:
        if self.read() != expected:
            raise RuntimeError("Replacement recovery history changed")
        # Preserve prior snapshots so bundle import can prove forward progress.
        self.tx["results"].setdefault(HA_PACKAGE_HISTORY, []).append(self._validate(value))
        self.journal.save()
