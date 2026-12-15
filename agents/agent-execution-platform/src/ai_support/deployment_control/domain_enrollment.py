"""Fixed-domain original custody and joined enrollment/Controller entry points."""

from __future__ import annotations

import asyncio
import sys
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic

import psycopg
from psycopg.rows import dict_row

from ai_support._protected_key import check_cancelled
from ai_support.contracts import strict_json
from ai_support.db.installation_schema import lock_schema, verify_schema
from ai_support.domain_budgets.enrollment_guard import _enter
from ai_support.domain_budgets.enrollment_records import (
    DOMAINS,
    EnrollmentCommand,
    EnrollmentError,
    require,
)
from ai_support.local_operators.installation import lock_platform

from .configuration_database import _ConfigurationDatabase, _require_unsealed
from .installation_database import _capture_originals, _sql_owner
from .installation_database_authority import _recheck
from .installation_database_child import _pair
from .installation_database_custody import InstallationDatabaseCleanupPending
from .installation_database_io import validate_payload
from .installation_issuer import _CUSTODY, _custody
from .installation_journal_custody import InstallationJournalCleanupPending
from .installation_observation import _Observation, _review_original_lineage
from .registry import _bounds, _owner


@dataclass(frozen=True, slots=True, repr=False)
class EnrollmentOriginalObservation:
    """Historical custody observation, without enrollment or forward schema authority."""

    domain: str
    database_operation_id: str
    forward_authorized: bool = False
    qualified_for_runtime: bool = False


@asynccontextmanager
async def _borrow_domain_originals(
    *,
    domain,
    environment_root,
    private_directory,
    runtime,
    witness,
    original_inputs,
    selection,
    review_inputs,
    verifier,
    cancel_event,
    expires_at,
):
    """Reuse fixed signed capture/review/witness owners; never substitute a selector for originals."""
    require(type(domain) is str and domain in DOMAINS)
    check_cancelled(cancel_event)
    require(type(expires_at) is datetime and expires_at.tzinfo is not None)
    remaining = (expires_at - datetime.now(UTC)).total_seconds()
    require(0 < remaining <= 420)
    end = monotonic() + remaining
    originals, original, selection, schema, captured = await _capture_originals(
        environment_root,
        private_directory,
        runtime,
        witness,
        original_inputs,
        selection,
        review_inputs,
        verifier,
        cancel_event,
        end,
        domain,
    )
    require(originals.profile.domain == domain)
    locator, locator_raw = await _review_original_lineage(
        originals,
        original,
        selection,
        schema,
        private_directory,
        runtime,
        witness,
        review_inputs,
        verifier,
        cancel_event,
        end,
    )
    _recheck(originals, runtime, witness)
    session = _Observation(
        originals,
        locator,
        runtime,
        witness,
        private_directory,
        cancel_event,
        end,
        schema=schema,
        captured=captured,
        locator_raw=locator_raw,
    )
    witness._acquire()
    try:
        sql_directory = private_directory / "sql"
        sql_directory.mkdir(mode=0o700)
        session.owners.sql = _sql_owner(sql_directory)
        await session.observe_external()
        yield session
    except BaseException as error:
        session.journal.stop.set()
        session.owners.retain(error)
        raise
    finally:
        if not await session.owners.close():
            raise InstallationDatabaseCleanupPending(session.owners) from None
    session.before_effect()


class _DomainEnrollmentOwner:
    """Exact active owner with the existing joined connection/cleanup lifecycle.

    Reusing those private lifecycle methods does not expose the configuration
    owner's unrelated import/publication APIs or widen their exact-type gates.
    """

    _local = _ConfigurationDatabase._local
    _identity = staticmethod(_ConfigurationDatabase._identity)
    _ca = _ConfigurationDatabase._ca
    _open = _ConfigurationDatabase._open
    _connect = _ConfigurationDatabase._connect
    _refresh = _ConfigurationDatabase._refresh
    _observe = _ConfigurationDatabase._observe
    _remove_ca = _ConfigurationDatabase._remove_ca
    _run = _ConfigurationDatabase._run
    close = _ConfigurationDatabase.close

    def __init__(
        self,
        lineage,
        borrowed,
        directory,
        cancel,
        expires,
        *,
        original_inputs,
        selection,
        review_inputs,
        verifier,
    ):
        _ConfigurationDatabase.__init__(self, lineage, borrowed, directory, cancel, expires)
        self._directory = directory / "domain-enrollment"
        self._inventory_connection = None
        self._inventory_policy = None
        self._current_source_connection = self._current_source_lease = None
        self._current_source_prephase = self._model_qualification_phase = None
        self._qualification_invocation = None
        self._qualification_sequence = 0
        self._policy_inputs = (original_inputs, selection, review_inputs, verifier)

    async def _cleanup(self):
        from .controller_authority import _join_qualification

        if not await _join_qualification(self):
            return False
        return await _ConfigurationDatabase._cleanup(self)

    async def _execute_model_qualification(self, controller, peer, selector_bytes):
        from .controller_authority import execute_model_qualification

        return await execute_model_qualification(self, controller, peer, selector_bytes)

    def __repr__(self):
        return "<PrivateDomainEnrollmentOwner redacted>"

    def __reduce_ex__(self, protocol):
        raise TypeError("Domain enrollment owners cannot be serialized")

    @contextmanager
    def _historical_transaction(self):
        self._local()
        connection = self._opened_connection
        payload = validate_payload(strict_json(self._lineage.payload_raw))
        domain = self._lineage.originals.profile.domain
        started = monotonic()
        with connection.transaction():
            _bounds(connection)
            _owner(connection, payload["binding"])
            lock_schema(connection)
            self._local()
            if domain == "application_db":
                verify_schema(connection, payload["binding"], payload["schema"])
                _enter(connection, domain, payload["origin"]["identity"])
                key = tuple(
                    payload["origin"]["identity"][k] for k in ("deployment_id", "environment_id")
                )
                lock_platform(connection, key)
                with connection.cursor(row_factory=dict_row) as cursor:
                    require(_pair(cursor, payload) == "present")
                    _require_unsealed(cursor, key)
            else:
                from ai_support.db.domain_installation_originals import observe_original
                from ai_support.db.domain_installation_schema import verify_schema as verify_domain

                verify_domain(connection, payload["binding"], payload["schema"])
                _enter(connection, domain, payload["origin"]["identity"])
                require(observe_original(connection, payload) == "present")
            self._local()
            yield connection
            self._local()
            require(monotonic() - started < 10)
        self._local()

    def _transaction(self):
        with self._historical_transaction():
            payload = validate_payload(strict_json(self._lineage.payload_raw))
        return EnrollmentOriginalObservation(
            self._lineage.originals.profile.domain, payload["origin"]["operation_id"]
        )

    @contextmanager
    def _current_source_transaction(self):
        """Private current-source custody; historical diagnostics keep their path."""
        from .c10_source_guard import _assert_current, _clear_prephase, _enter_current

        self._local()

        require(self._current_source_connection is None, "c10_source_lease_stale")
        connection = self._opened_connection
        try:
            with connection.transaction():
                self._current_source_connection = connection
                lease = _enter_current(self)
                payload = validate_payload(strict_json(self._lineage.payload_raw))
                key = tuple(
                    payload["origin"]["identity"][k] for k in ("deployment_id", "environment_id")
                )
                lock_platform(connection, key)
                with connection.cursor(row_factory=dict_row) as cursor:
                    require(_pair(cursor, payload) == "present")
                    _require_unsealed(cursor, key)
                _assert_current(self, lease)
                yield lease
                _assert_current(self, lease)
        finally:
            self._current_source_connection = self._current_source_lease = None
            _clear_prephase(self)
        self._local()

    def model_qualification_transaction(
        self, *, domain, selector_bytes, peer, expected_context_bytes
    ):
        """Fixed human-first Q phase within this owner's joined execution."""
        from .controller_authority import model_qualification_transaction

        return model_qualification_transaction(
            self,
            domain=domain,
            selector_bytes=selector_bytes,
            peer=peer,
            expected_context_bytes=expected_context_bytes,
        )

    async def observe(self):
        return await self._invoke(self._observe)

    async def _invoke(self, operation):
        try:
            return await self._run(operation)
        except (
            asyncio.CancelledError,
            EnrollmentError,
            InstallationDatabaseCleanupPending,
            InstallationJournalCleanupPending,
            *_CUSTODY,
        ):
            raise
        except (
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            OSError,
            RuntimeError,
            RecursionError,
            psycopg.Error,
        ) as error:
            _custody(error)
            raise EnrollmentError("domain_enrollment_original_unavailable") from None

    async def execute(self, raw_command):
        """Return the exact retained receipt only after original-owned commit."""
        from .domain_enrollment_effects import _execute

        command = EnrollmentCommand(raw_command)

        async def operation():
            return await _execute(self, command)

        return await self._invoke(operation)

    async def observe_command(self, raw_command):
        """Independently read exact retained command/history and current inventory."""
        from .domain_enrollment_effects import _observe_command

        command = EnrollmentCommand(raw_command)

        async def operation():
            return await _observe_command(self, command)

        return await self._invoke(operation)

    async def observe_inventory(self):
        """Bounded historical inventory; unsupported retained owners remain denied."""
        from .domain_enrollment_authority import _load
        from .domain_enrollment_inventory import _capture

        async def operation():
            await self._refresh()
            authority = None
            if self._lineage.originals.profile.domain != "application_db":
                from .domain_enrollment_policy import _prepare

                # Signature verification and original-policy binding finish before
                # the first SQL transaction/lock. No application import is invented.
                authority = _load(self)
                self._inventory_policy = await _prepare(self, authority)

            def capture():
                with self._historical_transaction() as connection:
                    selected = _load(self) if authority is None else authority
                    self._inventory_connection = connection
                    try:
                        return _capture(self, selected)
                    finally:
                        self._inventory_connection = None

            try:
                return await asyncio.to_thread(capture)
            finally:
                self._inventory_policy = None

        return await self._invoke(operation)


@asynccontextmanager
async def original_domain_enrollment(
    *,
    domain,
    environment_root,
    private_directory,
    runtime,
    witness,
    original_inputs,
    selection,
    review_inputs,
    verifier,
    cancel_event,
    expires_at,
):
    """Borrow exact historical originals with concrete bounded cleanup; never initialize them."""
    borrowed = _borrow_domain_originals(
        domain=domain,
        environment_root=environment_root,
        private_directory=private_directory,
        runtime=runtime,
        witness=witness,
        original_inputs=original_inputs,
        selection=selection,
        review_inputs=review_inputs,
        verifier=verifier,
        cancel_event=cancel_event,
        expires_at=expires_at,
    )
    owner = None
    consumer_error = None
    try:
        lineage = await borrowed.__aenter__()
        owner = _DomainEnrollmentOwner(
            lineage,
            borrowed,
            private_directory,
            cancel_event,
            expires_at,
            original_inputs=original_inputs,
            selection=selection,
            review_inputs=review_inputs,
            verifier=verifier,
        )
        await owner._run(owner._open, connected=False)
        try:
            yield owner
        except BaseException as error:
            consumer_error = error
            raise
    except (
        asyncio.CancelledError,
        EnrollmentError,
        InstallationDatabaseCleanupPending,
        InstallationJournalCleanupPending,
        *_CUSTODY,
    ):
        raise
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        OSError,
        RuntimeError,
        RecursionError,
        psycopg.Error,
    ) as error:
        if error is consumer_error:
            raise
        _custody(error)
        raise EnrollmentError("domain_enrollment_original_unavailable") from None
    finally:
        if owner is not None:
            owner._exit_arguments = sys.exc_info()
            if not await owner.close():
                raise InstallationDatabaseCleanupPending(owner) from None
            if owner._exit_error is not None and owner._exit_arguments[1] is None:
                if isinstance(owner._exit_error, asyncio.CancelledError):
                    raise asyncio.CancelledError
                raise EnrollmentError("domain_enrollment_original_unavailable") from None
