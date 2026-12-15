"""Original-owned finite three-domain assembly, without allocation permission.

The external custodian supplies authority and genesis. This module never creates
them, enrolls through fixture SQL, or turns a historical result into current use.
"""

from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import Event

from ai_support.contracts import canonical_json, strict_json
from ai_support.domain_budgets import c10_tail_storage
from ai_support.domain_budgets.enrollment_records import (
    DOMAINS,
    HEAD_BYTES,
    EnrollmentError,
    decode,
    digest,
    encode,
    require,
)
from ai_support.local_operators.journal_storage import (
    CurrentKeyObservation,
    JournalStorage,
    StorageObservation,
)

from . import allocation_assembly_records as records
from .budget_allocation_authority import _join as join_allocation
from .budget_allocation_authority import _purpose as allocation_purpose
from .domain_enrollment import original_domain_enrollment
from .domain_enrollment_authority import _load, _original_owner
from .domain_enrollment_effects import EnrollmentReadback
from .installation_database_io import validate_payload
from .installation_intent_state import protected

_FILE = "budget-allocation-assembly-authority.json"
_PURPOSE = "budget-allocation-authority.json"


@dataclass(frozen=True, slots=True, repr=False)
class DomainEnrollmentInputs:
    """Only the existing domain-original prerequisites; no caller effect seam."""

    environment_root: Path
    original_inputs: object
    selection: object
    review_inputs: object
    verifier: object
    runtime: object
    witness: object


class _Uncertain(Exception):
    """Stop at the last independently confirmed phase; do not retry a send."""


class _Assembly:
    def __init__(self, owners):
        require(type(owners) is dict and tuple(owners) == DOMAINS)
        self.owners = owners
        for owner in owners.values():
            _original_owner(owner)
        self.application = owners[DOMAINS[0]]
        self.journal = self.application._lineage.journal
        self.storage = self.journal.owners.storage
        require(type(self.storage) is JournalStorage, "allocation_assembly_storage")
        root = self.application._lineage.originals.root
        self.root = root
        self.root_identity = self.application._identity(root, directory=True)
        self.file_identity = self.application._identity(root / _FILE)
        self.purpose_identity = self.application._identity(root / _PURPOSE)
        self.raw = protected(root / _FILE, records.AUTHORITY_LIMIT)
        self.purpose_raw = protected(root / _PURPOSE, 1024**2)
        self.authority = records.authority(self.raw)
        self.intent = self.authority["intent"]
        self.intent_raw = encode(self.intent)
        self.intent_digest = digest(self.intent_raw)
        self.domain_authorities = {domain: _load(owner) for domain, owner in owners.items()}
        self.names = records.keys(
            self.storage.binding.namespace, self.intent["allocation_purpose_sha256"]
        )
        self.confirmed = None
        self._gate()

    def __repr__(self):
        return "<PrivateAllocationAssembly>"

    def __reduce_ex__(self, protocol):
        raise TypeError("Assembly custody cannot be serialized")

    def _gate(self):
        app = self.application
        for domain, owner in self.owners.items():
            _original_owner(owner)
            authority = self.domain_authorities[domain]
            authority.recheck()
            require(authority._owner is owner)
            selected, actual = self.intent["domains"][domain], authority.record.record
            require(actual["domain"] == domain)
            require(
                all(actual[k] == self.intent[k] for k in records.COMMON),
                "allocation_assembly_scope",
            )
            require(selected["enrollment_authority_sha256"] == authority.record.digest)
            require(all(selected[k] == actual[k] for k in records.DOMAIN_FIELDS if k in actual))
            require(selected["database_payload_sha256"] == digest(owner._lineage.payload_raw))
            require(selected["command"]["enrollment_id"] == actual["enrollment_id"])
        require(
            app._lineage.journal is self.journal and self.journal.owners.storage is self.storage
        )
        require(type(self.storage) is JournalStorage)
        require(app._identity(self.root, directory=True) == self.root_identity)
        require(app._identity(self.root / _FILE) == self.file_identity)
        require(app._identity(self.root / _PURPOSE) == self.purpose_identity)
        require(protected(self.root / _FILE, records.AUTHORITY_LIMIT) == self.raw)
        require(protected(self.root / _PURPOSE, 1024**2) == self.purpose_raw)
        payload = validate_payload(strict_json(app._lineage.payload_raw))
        purpose = allocation_purpose(self.purpose_raw)
        join_allocation(purpose, payload, app._lineage.originals.journal.installation)
        require(self.intent["allocation_purpose_sha256"] == digest(self.purpose_raw))
        require(self.intent["assembly_id"] == purpose["operation_id"])
        require(all(self.intent[k] == purpose[k] for k in records.COMMON))
        journal_original = app._lineage.originals.journal
        require(self.storage.binding.namespace == journal_original.binding.values()["key_prefix"])
        require(self.authority["journal_binding_sha256"] == digest(journal_original.binding.raw))
        require(self.authority["installation_locator_sha256"] == digest(app._lineage.locator_raw))
        require(
            self.authority["journal_pin_sha256"] == digest(canonical_json(payload["pin_record"]))
        )
        genesis = self.authority["genesis_head"]
        require(genesis["key"] == self.names["head"])
        raw = encode(records.genesis(self.intent_digest))
        require(genesis["sha256"] == digest(raw) and genesis["bytes"] == len(raw))
        require(app._identity(self.root, directory=True) == self.root_identity)
        require(app._identity(self.root / _FILE) == self.file_identity)
        require(app._identity(self.root / _PURPOSE) == self.purpose_identity)
        app._local()

    async def _policies(self):
        """Authenticate every signed policy before any assembly storage effect."""
        from .domain_enrollment_policy import _prepare

        for domain, owner in self.owners.items():
            authority = self.domain_authorities[domain]

            async def prepare(selected_owner=owner, selected_authority=authority):
                prepared = await _prepare(selected_owner, selected_authority)
                selected_owner._inventory_policy = prepared
                try:
                    prepared.recheck(selected_owner, selected_authority)
                finally:
                    selected_owner._inventory_policy = None

            await owner._invoke(prepare)
            self._gate()

    async def _call(self, method, *args, **kwargs):
        self._gate()
        # Existing journal owner joins its real SDK task on cancellation. It keeps
        # the original deadline and remains the sole storage cleanup owner.
        result = await self.journal.threaded(
            getattr(self.storage, method), *args, self.journal.expires(), **kwargs
        )
        self._gate()
        if not result.local_quiescent:
            raise _Uncertain
        return result

    async def _current(self, name):
        observed = await self._call(
            "current_key", self.names[name], cancel_event=self.application._cancel
        )
        require(type(observed) is CurrentKeyObservation)
        if observed.state == "unknown":
            raise _Uncertain
        return observed

    async def _exact(self, name, reference):
        records.reference(reference)
        result = await self._call("get", self.names[name], version_id=reference["version_id"])
        require(type(result) is StorageObservation)
        if result.state != "verified":
            raise _Uncertain
        require(result.version_id == reference["version_id"])
        require(records.object_reference(result.raw, result.version_id) == reference)
        return result.raw

    async def _write(self, name, raw, *, etag=None):
        result = await self._call("put", self.names[name], raw, etag=etag, create=etag is None)
        require(type(result) is StorageObservation)
        if result.state == "conflict" and etag is None:
            # A previous create may have committed before its reply was lost.
            # Recover only the exact immutable object; never choose another key.
            current = await self._current(name)
            if current.state != "object_response":
                raise _Uncertain
            require(current.raw == raw, "allocation_assembly_conflict")
            reference = records.object_reference(current.raw, current.version_id)
        elif result.state == "verified":
            require(result.raw in (None, raw))
            reference = records.object_reference(raw, result.version_id)
        else:
            raise _Uncertain
        require(await self._exact(name, reference) == raw)
        return reference

    async def _head(self):
        current = await self._current("head")
        if current.state != "object_response":
            raise _Uncertain
        reference = records.object_reference(current.raw, current.version_id)
        raw = await self._exact("head", reference)
        value = records.head(decode(raw))
        require(value["intent_sha256"] == self.intent_digest)
        selected, selected_ref = value, reference
        while selected["revision"]:
            prior_ref = selected["previous"]
            prior = records.head(decode(await self._exact("head", prior_ref)))
            require(prior["revision"] + 1 == selected["revision"])
            revision = selected["revision"]
            expected = records.successor(
                prior,
                prior_ref,
                intent_ref=selected["intent_ref"] if revision == 1 else None,
                ack_ref=selected["acknowledgments"][DOMAINS[(revision - 3) // 2]]
                if revision in (3, 5, 7)
                else None,
            )
            require(selected == expected, "allocation_assembly_history")
            selected, selected_ref = prior, prior_ref
        original = {k: self.authority["genesis_head"][k] for k in ("version_id", "sha256", "bytes")}
        require(
            selected == records.genesis(self.intent_digest) and selected_ref == original,
            "allocation_assembly_genesis",
        )
        if value["intent_ref"] is not None:
            require(await self._exact("intent", value["intent_ref"]) == self.intent_raw)
        self.confirmed = raw
        return value, reference, current.etag

    async def _still_current(self, reference):
        current = await self._current("head")
        if (
            current.state != "object_response"
            or records.object_reference(current.raw, current.version_id) != reference
        ):
            raise _Uncertain

    async def _observe(self, domain):
        self._gate()
        value = await self.owners[domain].observe_command(
            encode(self.intent["domains"][domain]["command"])
        )
        require(type(value) is EnrollmentReadback and value.qualified_for_runtime is False)
        require(
            value.domain == domain
            and value.authority_sha256
            == self.intent["domains"][domain]["enrollment_authority_sha256"]
        )
        require(value.command_sha256 == digest(encode(self.intent["domains"][domain]["command"])))
        head = decode(value.head_bytes, HEAD_BYTES)
        require(head["state"] == "enrolled", "allocation_assembly_closed")
        self._gate()
        return value, head

    async def _ack(self, domain):
        observed, head = await self._observe(domain)
        return records.acknowledgment(
            {
                "format": "aep.allocation-assembly-ack.v1",
                "intent_sha256": self.intent_digest,
                "domain": domain,
                "authority_sha256": observed.authority_sha256,
                "command_sha256": observed.command_sha256,
                "operation_sha256": digest(observed.operation_bytes),
                "receipt_sha256": digest(observed.receipt_bytes),
                "head_sha256": digest(observed.head_bytes),
                "revision": head["revision"],
                "fence": head["fence"],
                "state": "enrolled",
                "inventory_sha256": observed.inventory_sha256,
                "tail_sequence": observed.tail_sequence,
                "tail_sha256": observed.tail_sha256,
            }
        )

    async def _ancestry(self, domain, ack, observed):
        owner = self.owners[domain]
        if domain != "application_db":
            # The nonapplication profile has only enroll/terminal close; an
            # enrolled head has no successor which could replace its ack.
            require(digest(observed.head_bytes) == ack["head_sha256"])
            require(
                observed.tail_sequence == ack["tail_sequence"]
                and observed.tail_sha256 == ack["tail_sha256"]
            )
            return

        def read():
            with owner._current_source_transaction() as lease:
                authority = _load(owner)
                stored = c10_tail_storage._read(owner, lease, authority)
                require(decode(stored.head, HEAD_BYTES)["state"] == "enrolled")
                sequence = ack["tail_sequence"]
                require(sequence <= len(stored.tails))
                require(digest(stored.tails[sequence - 1]) == ack["tail_sha256"])
                prefix = c10_tail_storage._prefix_head(
                    authority.record, stored.operations, stored.tails[:sequence]
                )
                historic = decode(prefix, HEAD_BYTES)
                require(digest(prefix) == ack["head_sha256"])
                require(
                    (historic["revision"], historic["fence"], historic["inventory_sha256"])
                    == (ack["revision"], ack["fence"], ack["inventory_sha256"])
                )

        async def operation():
            return await asyncio.to_thread(read)

        await owner._invoke(operation)

    async def _validate_ack(self, domain, raw):
        ack = records.acknowledgment(decode(raw))
        require(ack["domain"] == domain and ack["intent_sha256"] == self.intent_digest)
        observed, head = await self._observe(domain)
        require(
            ack["authority_sha256"] == observed.authority_sha256
            and ack["command_sha256"] == observed.command_sha256
        )
        require(
            ack["operation_sha256"] == digest(observed.operation_bytes)
            and ack["receipt_sha256"] == digest(observed.receipt_bytes)
        )
        require(ack["inventory_sha256"] == observed.inventory_sha256)
        require(head["revision"] >= ack["revision"] and head["fence"] >= ack["fence"])
        await self._ancestry(domain, ack, observed)
        return observed

    async def _acknowledgments(self, head):
        verified = {}
        for domain, reference in head["acknowledgments"].items():
            if reference is not None:
                raw = await self._exact(domain, reference)
                verified[domain] = raw, await self._validate_ack(domain, raw)
        return verified

    async def run(self):
        state = "unknown"
        try:
            await self._policies()
            head, reference, etag = await self._head()
            await self._acknowledgments(head)
            while head["revision"] < 8:
                await self._still_current(reference)
                revision = head["revision"]
                intent_ref = ack_ref = None
                if revision == 0:
                    intent_ref = await self._write("intent", self.intent_raw)
                elif revision in (2, 4, 6):
                    domain = head["pending_domain"]
                    self._gate()
                    try:
                        await self.owners[domain].execute(
                            encode(self.intent["domains"][domain]["command"])
                        )
                    except EnrollmentError as error:
                        if str(error) == "domain_enrollment_original_unavailable":
                            raise _Uncertain from None
                        raise
                    self._gate()
                    existing = await self._current(domain)
                    if existing.state == "object_response":
                        ack_ref = records.object_reference(existing.raw, existing.version_id)
                        raw = await self._exact(domain, ack_ref)
                        await self._validate_ack(domain, raw)
                    else:
                        raw = encode(await self._ack(domain))
                        ack_ref = await self._write(domain, raw)
                elif revision == 7:
                    await self._acknowledgments(head)
                next_head = records.successor(
                    head, reference, intent_ref=intent_ref, ack_ref=ack_ref
                )
                raw = encode(next_head)
                await self._write("head", raw, etag=etag)
                self.confirmed = raw
                # Revalidate the real current chain before any later domain send.
                head, reference, etag = await self._head()
                await self._acknowledgments(head)
            self._gate()
            state = "complete"
        except _Uncertain:
            pass
        return records.AssemblyObservation(self.intent["assembly_id"], self.confirmed, state=state)


async def original_allocation_assembly(
    application_inputs,
    knowledge_inputs,
    memory_inputs,
    *,
    private_directory,
    cancel_event,
    expires_at,
):
    """Resume one custodian intent; return only after all original owners close."""
    selected = (application_inputs, knowledge_inputs, memory_inputs)
    require(all(type(value) is DomainEnrollmentInputs for value in selected))
    require(type(cancel_event) is Event)
    require(type(expires_at) is datetime and expires_at.tzinfo is not None)
    require(0 < (expires_at - datetime.now(UTC)).total_seconds() <= 420)
    directory = Path(private_directory)
    # Caller supplies an already protected empty workspace. Fixed child names
    # are exclusively created; no existing custody tree is adopted or deleted.
    from .configuration_database import _ConfigurationDatabase

    _ConfigurationDatabase._identity(directory, directory=True)
    require(not any(directory.iterdir()))
    children = []
    try:
        async with AsyncExitStack() as stack:
            owners = {}
            for domain, inputs in zip(DOMAINS, selected, strict=True):
                child = directory / domain
                child.mkdir(mode=0o700)
                children.append(child)
                owners[domain] = await stack.enter_async_context(
                    original_domain_enrollment(
                        domain=domain,
                        environment_root=inputs.environment_root,
                        private_directory=child,
                        runtime=inputs.runtime,
                        witness=inputs.witness,
                        original_inputs=inputs.original_inputs,
                        selection=inputs.selection,
                        review_inputs=inputs.review_inputs,
                        verifier=inputs.verifier,
                        cancel_event=cancel_event,
                        expires_at=expires_at,
                    )
                )
            result = await _Assembly(owners).run()
        return result
    finally:
        # Originals/SQL owners retain any nonempty cleanup-pending directory.
        for child in reversed(children):
            with suppress(OSError):
                child.rmdir()


# Only this context retains the children. The private handle never transports
# originals to an unregistered caller or grants permission to publish.
_PREPARATIONS = {}


@dataclass(frozen=True, eq=False, slots=True, repr=False)
class _Preparation:
    owner: object
    proof: object
    joint: object
    connection: object
    cancel: object
    stop: object
    end: float
    expires: datetime

    def __reduce_ex__(self, protocol):
        raise TypeError("Allocation preparation cannot be serialized")

    def check(self):
        owner = self.owner
        require(_PREPARATIONS.get(owner) is self, "allocation_preparation_unavailable")
        require(
            owner._opened_connection is self.connection
            and owner._cancel is self.cancel
            and owner._stop is self.stop
            and owner._end == self.end
            and owner._expires == self.expires
        )
        self.joint._local()


def _require_allocation_preparation(owner):
    from .configuration_database import _require_asa_owner

    proof = _require_asa_owner(owner)
    state = _PREPARATIONS.get(owner)
    require(
        type(state) is _Preparation and state.proof is proof and state.owner is owner,
        "allocation_preparation_unavailable",
    )
    state.check()
    state.joint.recheck()
    return state


@dataclass(frozen=True, slots=True, repr=False)
class _VerifiedAssembly:
    confirmed: bytes
    application_ack: bytes
    accounting: bytes


def _domain_reference(domain, original, observed):
    """Project the authenticated current readback separately from historical enrollment."""
    require(type(observed) is EnrollmentReadback and observed.domain == domain)
    head = decode(observed.head_bytes, HEAD_BYTES)
    command = original["command"]
    require(
        observed.authority_sha256 == original["enrollment_authority_sha256"]
        and observed.command_sha256 == digest(encode(command))
        and head["state"] == "enrolled"
        and head["inventory_sha256"] == observed.inventory_sha256
        and head["tail_sha256"] == observed.tail_sha256
    )
    if domain == "application_db":
        require(
            head["tail_sequence"] == observed.tail_sequence
            and head["source_sha256"] == observed.source_sha256
        )
    else:
        require(observed.source_sha256 == observed.inventory_sha256)
    return dict(
        enrollment_id=command["enrollment_id"],
        authority_sha256=observed.authority_sha256,
        command_sha256=observed.command_sha256,
        receipt_sha256=digest(observed.receipt_bytes),
        head_sha256=digest(observed.head_bytes),
        fence=head["fence"],
        tail_sequence=observed.tail_sequence,
        tail_sha256=observed.tail_sha256,
        source_sha256=observed.source_sha256,
        inventory_sha256=observed.inventory_sha256,
        database_origin_sha256=original["database_origin_sha256"],
        schema_origin_sha256=original["schema_origin_sha256"],
        binding_sha256=original["binding_sha256"],
    )


async def _verify_complete(owner, joint):
    """Authenticate retained history only. Never resume an assembly or enroll."""
    assembly = joint.assembly
    joint.recheck()
    await owner._refresh()
    joint.recheck()
    await assembly._policies()
    joint.recheck()
    head, reference, _ = await assembly._head()
    joint.recheck()
    require(
        head["revision"] == 8 and all(head["acknowledgments"].values()),
        "allocation_assembly_incomplete",
    )
    confirmed = assembly.confirmed
    verified = await assembly._acknowledgments(head)
    joint.recheck()
    await assembly._still_current(reference)
    joint.recheck()
    require(type(confirmed) is bytes and confirmed == assembly.confirmed)
    from .budget_allocation_records import accounting

    require(set(verified) == set(DOMAINS), "allocation_assembly_incomplete")
    closure = accounting(
        dict(
            assembly_intent_sha256=assembly.intent_digest,
            assembly_receipt_sha256=digest(confirmed),
            domains={
                domain: _domain_reference(
                    domain, assembly.intent["domains"][domain], verified[domain][1]
                )
                for domain in DOMAINS
            },
        )
    )
    return _VerifiedAssembly(confirmed, verified["application_db"][0], encode(closure))


@asynccontextmanager
async def _original_allocation_preparation(
    owner, application_inputs, knowledge_inputs, memory_inputs, *, private_directory
):
    from .allocation_current_custody_authority import _load as load_joint
    from .configuration_database import _require_asa_owner

    proof = _require_asa_owner(owner)
    require(not owner._busy and not owner._workers and owner not in _PREPARATIONS)
    selected = (application_inputs, knowledge_inputs, memory_inputs)
    require(all(type(item) is DomainEnrollmentInputs for item in selected))
    require(len({id(item.witness) for item in selected}) == len(DOMAINS))
    directory = Path(private_directory)
    owner._identity(directory, directory=True)
    require(not any(directory.iterdir()))
    children = []
    _PREPARATIONS[owner] = None
    try:
        async with AsyncExitStack() as stack:

            async def open_originals():
                domains = {}
                for domain, item in zip(DOMAINS, selected, strict=True):
                    require(_require_asa_owner(owner) is proof)
                    child = directory / domain
                    child.mkdir(mode=0o700)
                    children.append(child)
                    domains[domain] = await stack.enter_async_context(
                        original_domain_enrollment(
                            domain=domain,
                            environment_root=item.environment_root,
                            private_directory=child,
                            runtime=item.runtime,
                            witness=item.witness,
                            original_inputs=item.original_inputs,
                            selection=item.selection,
                            review_inputs=item.review_inputs,
                            verifier=item.verifier,
                            cancel_event=owner._cancel,
                            expires_at=owner._expires,
                        )
                    )
                    require(_require_asa_owner(owner) is proof)
                joint = load_joint(owner, domains)
                await _verify_complete(owner, joint)
                return joint

            try:
                joint = await owner._invoke(open_originals)
                require(_require_asa_owner(owner) is proof)
                _PREPARATIONS[owner] = _Preparation(
                    owner,
                    proof,
                    joint,
                    owner._opened_connection,
                    owner._cancel,
                    owner._stop,
                    owner._end,
                    owner._expires,
                )
                _require_allocation_preparation(owner)
                yield
            finally:
                # _invoke may stop waiting before a shielded worker finishes.
                # Invalidate first and keep all children alive through its join.
                from .budget_allocation_publication import _ATTEMPTS

                previous = _PREPARATIONS[owner]
                _PREPARATIONS[owner] = None
                pending = tuple(owner._workers)
                if pending:
                    joined = asyncio.gather(*pending, return_exceptions=True)
                    cancelled = False
                    while not joined.done():
                        try:
                            await asyncio.shield(joined)
                        except asyncio.CancelledError:
                            cancelled = True
                    _ATTEMPTS.pop(previous, None)
                    if cancelled:
                        raise asyncio.CancelledError
                else:
                    _ATTEMPTS.pop(previous, None)
    finally:
        _PREPARATIONS.pop(owner, None)
        for child in reversed(children):
            with suppress(OSError):
                child.rmdir()
