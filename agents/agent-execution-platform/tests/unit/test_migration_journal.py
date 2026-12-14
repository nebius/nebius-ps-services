"""Migration purposes and exact conditional-write custody refusal models."""

import asyncio
from types import SimpleNamespace

import pytest

from ai_support.deployment_control.migration_journal import _MigrationJournalOwner
from ai_support.deployment_control.runtime_journal import _JournalOwner
from ai_support.local_operators import journal
from ai_support.local_operators.__main__ import main
from ai_support.local_operators.inputs import LocalOperatorError
from ai_support.local_operators.migration_journal import LocalJournalAttachment, LocalJournalFreeze
from ai_support.local_operators.runtime_journal import LocalJournalObserver, LocalJournalPublisher


def test_exact_migration_facades_cannot_consume_runtime_or_other_purpose():
    for facade in (LocalJournalAttachment, LocalJournalFreeze):
        for value in (
            None,
            object(),
            SimpleNamespace(local=lambda: None),
            _JournalOwner.__new__(_JournalOwner),
        ):
            with pytest.raises(LocalOperatorError):
                facade(value)
    for purpose, facade in (("attachment", LocalJournalFreeze), ("freeze", LocalJournalAttachment)):
        owner = _MigrationJournalOwner.__new__(_MigrationJournalOwner)
        owner._purpose = purpose
        owner.local = lambda: None
        for rejected in (facade, LocalJournalPublisher, LocalJournalObserver):
            with pytest.raises(LocalOperatorError):
                rejected(owner)
        with pytest.raises(AttributeError):
            owner.purpose = "publication"
    assert not hasattr(journal, "LocalJournal")


@pytest.mark.parametrize("action", ["reserve", "settle", "freeze", "observe"])
def test_attachment_cannot_dispatch_other_purposes(action):
    owner = _MigrationJournalOwner.__new__(_MigrationJournalOwner)
    owner._purpose, owner._action_started = "attachment", True
    with pytest.raises(LocalOperatorError):
        asyncio.run(owner.call(action))
    with pytest.raises(LocalOperatorError):
        asyncio.run(owner.freeze_head())
    assert not hasattr(owner, "put")


def test_lost_reservation_reply_never_permits_retry_or_head_write():
    owner = _MigrationJournalOwner.__new__(_MigrationJournalOwner)
    owner._purpose, owner._action_started = "freeze", True
    owner._reservation_attempted, owner._freeze_dispatched = False, False
    owner._reserved = None
    calls = []

    async def lost(action, data):
        calls.append(action)
        raise LocalOperatorError("inert lost COMMIT acknowledgment")

    owner._call = lost

    async def run():
        with pytest.raises(LocalOperatorError):
            await owner.call("reserve", request={})
        with pytest.raises(LocalOperatorError):
            await owner.call("reserve", request={})
        with pytest.raises(LocalOperatorError):
            await owner.freeze_head()
        with pytest.raises(LocalOperatorError):
            await owner.call("settle", operation_id="freeze-inert", request={}, receipt={})

    asyncio.run(run())
    assert calls == ["reserve"]


@pytest.mark.parametrize("action", ["journal-attach", "journal-freeze"])
@pytest.mark.parametrize(
    "flag",
    [
        "database",
        "binding",
        "profile",
        "recovery-generation",
        "kubernetes-runtime",
        "journal-binding",
        "journal-installation",
    ],
)
def test_migration_cli_rejects_raw_selectors_before_loading(action, flag, monkeypatch):
    from ai_support.local_operators import original_inputs

    def forbidden(*_):
        raise AssertionError("Removed raw selector reached credential loading")

    monkeypatch.setattr(original_inputs, "load_journal_migration_inputs", forbidden)
    with pytest.raises(SystemExit) as error:
        main(
            [
                action,
                "--installation-inputs-file",
                "/unused",
                "--command-file",
                "/unused",
                "--" + flag + "-file",
                "/unused",
            ]
        )
    assert error.value.code == 2
