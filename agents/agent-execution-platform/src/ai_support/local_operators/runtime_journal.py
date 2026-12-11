"""Disjoint finite journal purposes through the exact live original-runtime owner."""

from dataclasses import asdict

from ai_support.contracts import canonical_json

from .inputs import require, revision, text
from .journal import (
    ZERO,
    JournalReader,
    ObjectVersion,
    PublicationObservation,
    digest,
    validate_entry,
)
from .journal_storage import version
from .journal_transactions import JournalTransactions
from .replay import derive_denials


def _prefix_limits(max_entries, max_bytes):
    require(type(max_entries) is int and 0 <= max_entries <= 4096)
    require(type(max_bytes) is int and 1 <= max_bytes <= 16 * 1024 * 1024)


def _observed_denials(scope, binding, pin, observed, entries, report, max_entries, max_bytes):
    """Prepare all result bytes inside the original owner's joined CPU worker."""
    projection = derive_denials(
        scope,
        binding,
        pin=pin,
        head=observed.raw,
        head_version=observed.object_version,
        entries_descending=entries,
        max_entries=max_entries,
        max_bytes=max_bytes,
    )
    return canonical_json(
        {
            "format": "aep.local-journal-observed-denials.v1",
            "sealed_source": report,
            "denial_projection": projection.values(),
            "applied": False,
            "source_history_complete": False,
            "recovery_authorized": False,
        }
    )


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

    async def verify_frozen_prefix(self, *, max_entries, max_bytes):
        """Verify all published links; this diagnostic grants no recovery authority."""
        return await self._verify_prefix(max_entries=max_entries, max_bytes=max_bytes, sealed=False)

    async def verify_sealed_source(self, *, max_entries, max_bytes):
        """Join every frozen entry to this sealed source, without recovery authority."""
        return await self._verify_prefix(max_entries=max_entries, max_bytes=max_bytes, sealed=True)

    async def derive_sealed_denials(self, *, max_entries, max_bytes):
        """Derive unapplied restrictions from this same original-bound observation."""
        return await self._verify_prefix(
            max_entries=max_entries, max_bytes=max_bytes, sealed=True, derive=True
        )

    async def _verify_prefix(self, *, max_entries, max_bytes, sealed, derive=False):
        _prefix_limits(max_entries, max_bytes)
        owner = self._owner
        owner.begin_action()
        await owner.call("pin")
        source = await owner.call("sealed-source") if sealed else None
        await owner.fresh()
        observed = await owner.prefix_head()
        head = observed.values()
        require(head["phase"] == "frozen" and head["sequence"] <= max_entries)
        if source is not None:
            require(
                head["sequence"] == source["seal"]["sequence"]
                and head["event_sha256"] == source["seal"]["head_sha256"]
            )
        sequence = head["sequence"]
        reference, expected_hash = head["entry"], head["event_sha256"]
        verified_bytes = 0
        entries = []
        while sequence:
            exact = ObjectVersion.parse(reference, self.binding.entry_key(self.scope, sequence))
            require(verified_bytes + exact.bytes <= max_bytes)
            raw, _ = await owner.exact(exact)
            entry = validate_entry(raw, self.scope, self.binding, sequence)
            require(entry["event_sha256"] == expected_hash)
            if source is not None:
                publication = await owner.call("observe", operation_id="publish-" + str(sequence))
                require(
                    publication["kind"] == "publish"
                    and publication["state"] == "verified"
                    and publication["request"]["entry"] == entry
                    and publication["receipt"]["entry"] == asdict(exact)
                )
            if derive:
                entries.append((exact, raw))
            verified_bytes += len(raw)
            reference, expected_hash = entry["previous_entry"], entry["previous_sha256"]
            sequence -= 1
        require(reference is None and expected_hash == ZERO)
        genesis = await owner.prefix_genesis()
        report = {
            "format": (
                "aep.local-journal-sealed-source.v1"
                if sealed
                else "aep.local-journal-frozen-prefix.v1"
            ),
            **(
                {"mutation_seal": source["seal"], "sealed_source_matches_prefix": True}
                if source is not None
                else {}
            ),
            "observed_head": observed.record(),
            "genesis_head": asdict(genesis),
            "verified_entries": head["sequence"],
            "verified_entry_bytes": verified_bytes,
            "limits": {"max_entries": max_entries, "max_bytes": max_bytes},
            "source_history_complete": False,
            "recovery_authorized": False,
        }
        if derive:
            result = await owner.threaded(
                _observed_denials,
                self.scope,
                self.binding,
                owner.lineage.originals.journal.pin,
                observed,
                entries,
                report,
                max_entries,
                max_bytes,
            )
        if source is not None:
            require(await owner.call("sealed-source") == source)
        require((await owner.prefix_head()).record() == observed.record())
        await owner.fresh()
        require(owner.quiet())
        return result if derive else canonical_json(report)
