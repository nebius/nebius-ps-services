"""Disjoint finite journal purposes through the exact live original-runtime owner."""

from dataclasses import asdict

from ai_support.contracts import canonical_json

from .inputs import require, revision, text
from .journal import JournalReader, ObjectVersion, PublicationObservation, digest
from .journal_storage import version
from .journal_transactions import JournalTransactions


class LocalJournalPublisher:
    def __init__(self, owner):
        from ai_support.deployment_control.runtime_journal import _JournalOwner

        require(type(owner) is _JournalOwner)
        require(owner.purpose == "publication")
        owner.local()
        self._owner = owner
        self.scope, self.binding = owner.scope, owner.binding

    async def publish_next(self):
        owner = self._owner
        owner.begin_action()
        operation_id = None
        try:
            await owner.call("pin")
            previous = await owner.head()
            head = previous.values()
            require(head["phase"] == "publishing")
            sequence = revision(head["sequence"] + 1)
            operation_id = "publish-" + str(sequence)
            # The child only returns this result after acknowledged COMMIT.
            reserved = await owner.call("reserve", predecessor=previous.record())
            require(reserved["operation_id"] == operation_id)
            request = reserved["request"]
            entry = request["entry"]
            raw = canonical_json(entry)
            target_key = self.binding.entry_key(self.scope, sequence)
            put = await owner.put(target_key, raw, create=True)
            if put.state == "conflict" and put.local_quiescent:
                current = JournalReader._verified(await owner.current(target_key))
                require(current.raw == raw)
                entry_version = ObjectVersion(
                    target_key, version(current.version_id), digest(raw), len(raw)
                )
            else:
                JournalReader._verified(put)
                entry_version = ObjectVersion(
                    target_key, version(put.version_id), digest(raw), len(raw)
                )
            await owner.exact(entry_version)
            target = {
                **head,
                "revision": revision(head["revision"] + 1),
                "sequence": sequence,
                "event_sha256": entry["event_sha256"],
                "entry": asdict(entry_version),
            }
            # This call refreshes originals and credential custody independently.
            written = await owner.put(
                self.binding.head_key(self.scope), canonical_json(target), etag=previous.etag
            )
            if written.state == "conflict" and written.local_quiescent:
                return PublicationObservation("conflict", owner.quiet(), operation_id)
            JournalReader._verified(written)
            observed = await owner.head()
            require(
                observed.values() == target
                and observed.object_version.version_id == written.version_id
            )
            receipt = {
                "scope": target["scope"],
                "sequence": sequence,
                "event_sha256": entry["event_sha256"],
                "entry": asdict(entry_version),
                "observed_head": observed.record(),
            }
            await owner.call("settle", operation_id=operation_id, request=request, receipt=receipt)
            return PublicationObservation(
                "verified", owner.quiet(), operation_id, canonical_json(receipt)
            )
        except (ValueError, TypeError, KeyError, OSError):
            # Unknown remote/SQL outcomes remain reserved. Never retry, refund or
            # settle from a diagnostic observation after losing an acknowledgment.
            return PublicationObservation("unknown", owner.quiet(), operation_id)


class LocalJournalObserver:
    def __init__(self, owner):
        from ai_support.deployment_control.runtime_journal import _JournalOwner

        require(type(owner) is _JournalOwner)
        require(owner.purpose == "observation")
        owner.local()
        self._owner = owner
        self.scope, self.binding = owner.scope, owner.binding

    async def reconcile_publication(self, operation_id):
        text(operation_id)
        owner = self._owner
        owner.begin_action()
        row = await owner.call("observe", operation_id=operation_id)
        require(row["operation_id"] == operation_id)
        row = {key: value for key, value in row.items() if key != "operation_id"}
        await owner.fresh()
        observed = await owner.head()
        raw = None
        if row["kind"] == "publish":
            sequence = row["request"]["entry"]["sequence"]
            reference = ObjectVersion.parse(
                observed.values()["entry"], self.binding.entry_key(self.scope, sequence)
            )
            raw, _ = await owner.exact(reference)
        receipt = JournalTransactions(self.scope, self.binding, None).reconciliation(
            operation_id, row, observed, raw, owner.pin
        )
        # A valid object response is insufficient after original custody drifts.
        await owner.fresh()
        require(owner.quiet())
        return PublicationObservation("verified", True, operation_id, receipt)

    async def read_verified_entry(self, reference, sequence):
        sequence = revision(sequence)
        reference = ObjectVersion.parse(reference, self.binding.entry_key(self.scope, sequence))
        owner = self._owner
        owner.begin_action()
        await owner.call("pin")
        await owner.fresh()
        result = await owner.read_entry(reference, sequence)
        await owner.fresh()
        require(owner.quiet())
        return canonical_json(result)
