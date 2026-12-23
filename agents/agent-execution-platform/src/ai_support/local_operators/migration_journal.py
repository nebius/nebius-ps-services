"""Separate original migration attachment and one-shot published-prefix freeze."""

from ai_support.contracts import canonical_json

from .inputs import require, revision, text
from .journal import FrozenPublishedPrefix, JournalReader, PublicationObservation
from .journal_transactions import JournalTransactions


class LocalJournalAttachment:
    def __init__(self, owner):
        from ai_support.deployment_control.migration_journal import _MigrationJournalOwner

        require(type(owner) is _MigrationJournalOwner and owner.purpose == "attachment")
        owner.local()
        self._owner = owner

    async def attach_journal(self):
        owner = self._owner
        owner.begin_action()
        await owner.fresh()
        await owner.head()
        await owner.call("attach")
        # A successful COMMIT reply does not replace independent SQL readback.
        await owner.call("pin")
        observed = await owner.head()
        await owner.fresh()
        require(owner.quiet())
        return observed


class LocalJournalFreeze:
    def __init__(self, owner):
        from ai_support.deployment_control.migration_journal import _MigrationJournalOwner

        require(type(owner) is _MigrationJournalOwner and owner.purpose == "freeze")
        owner.local()
        self._owner = owner

    async def freeze_published(self, expected_head, freeze_id):
        text(freeze_id)
        owner = self._owner
        owner.begin_action()
        algorithms = JournalTransactions(owner.scope, owner.binding, None)
        algorithms.observed_head(expected_head, owner.pin)
        operation_id = None
        try:
            await owner.call("pin")
            previous = await owner.head()
            require(previous.record() == expected_head)
            head = previous.values()
            require(head["phase"] == "publishing")
            target = {
                **head,
                "revision": revision(head["revision"] + 1),
                "phase": "frozen",
                "freeze_id": freeze_id,
            }
            request = {"head": target, "predecessor": previous.record()}
            operation_id = algorithms.freeze_request(request, owner.pin)
            reserved = await owner.call("reserve", request=request)
            require(reserved == {"operation_id": operation_id, "request": request})
            written = await owner.freeze_head()
            if written.state == "conflict" and written.local_quiescent:
                return PublicationObservation("conflict", owner.quiet(), operation_id)
            JournalReader._verified(written)
            observed = await owner.head()
            require(
                observed.values() == target
                and observed.object_version.version_id == written.version_id
            )
            receipt = {
                "scope": head["scope"],
                "freeze_id": freeze_id,
                "observed_head": observed.record(),
            }
            await owner.call("settle", operation_id=operation_id, request=request, receipt=receipt)
            await owner.fresh()
            require(owner.quiet())
            return FrozenPublishedPrefix(canonical_json(head["scope"]), freeze_id, observed)
        except (ValueError, TypeError, KeyError, OSError):
            return PublicationObservation("unknown", owner.quiet(), operation_id)
