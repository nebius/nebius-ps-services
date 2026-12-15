"""Private original-bound database custody; observations never authorize an import."""

from __future__ import annotations

import asyncio
import os
import stat
import sys
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Event, current_thread
from time import monotonic
from weakref import WeakKeyDictionary

import psycopg
from psycopg import pq
from psycopg.rows import dict_row

from ai_support._protected_key import check_cancelled
from ai_support.contracts import strict_json
from ai_support.db.installation_schema import lock_schema, verify_schema
from ai_support.local_operators.installation import lock_platform

from .installation_database_child import _pair, connection_parameters
from .installation_database_custody import InstallationDatabaseCleanupPending
from .installation_database_io import CA_BYTES, validate_payload
from .installation_intent_state import protected, require
from .installation_issuer import _CUSTODY, _custody, _joined
from .installation_journal_custody import InstallationJournalCleanupPending
from .installation_observation import _borrow_original_custody
from .registry import _bounds, _owner

_ASA_OWNERS = WeakKeyDictionary()
_CASE_INVOCATIONS = {}
_CASE_OWNERS = WeakKeyDictionary()


@dataclass(frozen=True, slots=True, repr=False)
class _AsaProvenance:
    lineage: object
    pid: int
    thread: object
    loop: object


def _require_asa_owner(owner):
    # Only the context manager admits an owner after real original custody opens.
    # A constructor, lookalike or detached caller record is not that admission.
    require(type(owner) is _ConfigurationDatabase and owner in _ASA_OWNERS)
    proof = _ASA_OWNERS[owner]
    require(type(proof) is _AsaProvenance and proof.pid == os.getpid())
    require(proof.thread is current_thread())
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        raise ValueError("configuration_database_unresolved") from None
    require(proof.loop is loop)
    require(proof.lineage is owner._lineage)
    owner._local()
    return proof


def _require_asa_worker(owner, proof, task, thread):
    """Check the fixed reader closure's joined SQL execution, never caller entry."""
    require(type(owner) is _ConfigurationDatabase and _ASA_OWNERS.get(owner) is proof)
    require(type(proof) is _AsaProvenance and proof.pid == os.getpid())
    require(thread is current_thread() and thread is not proof.thread)
    require(
        owner._busy
        and tuple(owner._workers) == (task,)
        and not task.done()
        and task.get_loop() is proof.loop
    )
    require(proof.lineage is owner._lineage)
    owner._local()


class ConfigurationDatabaseError(ValueError):
    def __init__(self):
        super().__init__("configuration_database_unresolved")


def _require_unsealed(connection, key):
    # This owner never writes the platform row. SHARE blocks seal/recovery
    # changes without conflicting with lifecycle-first historical readers.
    row = connection.execute(
        "SELECT mutation_seal FROM aep.local_platforms WHERE deployment_id=%s "
        "AND environment_id=%s FOR SHARE",
        key,
    ).fetchone()
    require(row is not None and row["mutation_seal"] is None)


@dataclass(frozen=True, slots=True, repr=False)
class ConfigurationDatabaseObservation:
    """Nonsecret diagnostic at the SQL observation point, never retained permission."""

    state: str
    operation_id: str
    implementation: str
    libpq_version: int


class _ConfigurationDatabase:
    def __init__(self, lineage, borrowed, directory, cancel, expires):
        self._lineage, self._borrowed = lineage, borrowed
        self._directory = directory / "configuration-database"
        self._cancel, self._stop = cancel, Event()
        self._expires = min(expires, datetime.now(UTC) + timedelta(seconds=60))
        self._end = min(
            lineage.end, monotonic() + (self._expires - datetime.now(UTC)).total_seconds()
        )
        lineage.end = lineage.journal.end = self._end
        self._active, self._busy = True, False
        self._workers = set()
        self._connection = self._opened_connection = None
        self._allocation_inventory_connection = None
        self._directory_identity = self._ca_identity = None
        self._ca_complete = False
        self._ca_removed = self._directory_removed = False
        self._cleanup_task = self._exit_task = None
        self._exit_arguments = (None, None, None)
        self._exit_error = self._pending_custody = None
        self._cleanup_cancelled = False

    def __repr__(self):
        return "<PrivateConfigurationDatabase redacted>"

    def __reduce_ex__(self, protocol):
        raise TypeError("Configuration database owners cannot be serialized")

    def _local(self, *, connected=True):
        require(self._active)
        check_cancelled(self._cancel)
        check_cancelled(self._stop)
        require(monotonic() < self._end and datetime.now(UTC) < self._expires)
        self._lineage.before_effect()
        if connected:
            require(
                self._connection is self._opened_connection
                and self._opened_connection is not None
                and not self._opened_connection.closed
            )

    @staticmethod
    def _identity(path, *, directory=False):
        info = path.lstat()
        require(
            (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))
            and info.st_uid == os.geteuid()
            and not info.st_mode & 0o077
            and path.resolve() == path
            and (directory or info.st_nlink == 1)
        )
        return info.st_dev, info.st_ino, info.st_mode, info.st_uid

    def _ca(self):
        require(self._ca_complete)
        require(self._identity(self._directory, directory=True) == self._directory_identity)
        path = self._directory / "ca.pem"
        require(self._identity(path) == self._ca_identity)
        require(protected(path, CA_BYTES) == self._lineage.originals.ca)
        return path

    async def _open(self):
        self._local(connected=False)
        self._directory.mkdir(mode=0o700)
        self._directory_identity = self._identity(self._directory, directory=True)
        path = self._directory / "ca.pem"
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o400)
        with os.fdopen(descriptor, "wb") as stream:
            info = os.fstat(stream.fileno())
            self._ca_identity = info.st_dev, info.st_ino, info.st_mode, info.st_uid
            require(self._identity(path) == self._ca_identity)
            stream.write(self._lineage.originals.ca)
            stream.flush()
            os.fsync(stream.fileno())
        self._ca_complete = True
        await asyncio.to_thread(self._connect)
        self._local()
        await self._observe()

    def _connect(self):
        self._local(connected=False)
        require(pq.__impl__ == "binary" and 180000 <= pq.version() < 190000)
        payload = validate_payload(strict_json(self._lineage.payload_raw))
        parameters = connection_parameters(payload, self._lineage.originals.password, self._ca())
        # Capture the actual connection before any fallible post-connect gate.
        self._opened_connection = psycopg.connect(autocommit=True, **parameters)
        self._connection = self._opened_connection
        self._local()
        require(self._opened_connection.pgconn.ssl_in_use)

    async def _refresh(self):
        self._local()
        # External refresh cannot execute while the SQL transaction holds locks.
        await self._lineage.readback()
        await self._lineage.journal.threaded(self._lineage.completed)
        self._local()

    async def _observe(self):
        await self._refresh()
        result = await asyncio.to_thread(self._transaction)
        self._local()
        return result

    @contextmanager
    def _original_transaction(self):
        self._local()
        connection = self._opened_connection
        payload = validate_payload(strict_json(self._lineage.payload_raw))
        started = monotonic()
        with connection.transaction():
            # Row locking requires a normal transaction; the prologue changes no rows.
            _bounds(connection)
            _owner(connection, payload["binding"])
            self._local()
            lock_schema(connection)
            self._local()
            verify_schema(connection, payload["binding"], payload["schema"])
            self._local()
            identity = payload["origin"]["identity"]
            key = identity["deployment_id"], identity["environment_id"]
            lock_platform(connection, key)
            self._local()
            with connection.cursor(row_factory=dict_row) as cursor:
                require(_pair(cursor, payload) == "present")
                _require_unsealed(cursor, key)
            self._local()
            yield connection
            self._local()
            require(monotonic() - started < 10)
        self._local()

    def _transaction(self):
        with self._original_transaction():
            payload = validate_payload(strict_json(self._lineage.payload_raw))
        return ConfigurationDatabaseObservation(
            "present", payload["origin"]["operation_id"], pq.__impl__, pq.version()
        )

    async def _run(self, operation, *, connected=True):
        self._local(connected=connected)
        require(not self._busy)
        self._busy = True
        task = asyncio.create_task(operation())
        self._workers.add(task)
        task.add_done_callback(self._workers.discard)

        async def joined():
            return await asyncio.shield(task)

        try:
            return await _joined(joined(), self._cancel, self._end, self._stop)
        except BaseException as error:
            self._active = False
            self._lineage.owners.retain(error)
            raise
        finally:
            self._busy = False

    async def observe(self):
        return await self._invoke(self._observe)

    async def register_budget_allocation(self, raw_command: bytes) -> bytes:
        from .budget_allocation_publication import _original_entry

        return await _original_entry(self, raw_command, "register")

    async def publish_budget_allocation(self, raw_command: bytes) -> bytes:
        from .budget_allocation_publication import _original_entry

        return await _original_entry(self, raw_command, "publish")

    async def revoke_budget_allocation(self, raw_command: bytes) -> bytes:
        from .budget_allocation_publication import _original_entry

        return await _original_entry(self, raw_command, "revoke")

    async def observe_control_launch_intent(
        self, *, current_inputs, current_selection, current_review, verifier
    ):
        """Observe fixed pre-Job originals; never authorize launch effects."""
        from .control_launch_authority import _entry, _observe

        _entry(self)

        async def operation():
            return await _observe(
                self,
                current_inputs=current_inputs,
                current_selection=current_selection,
                current_review=current_review,
                verifier=verifier,
            )

        return await self._invoke(operation)

    async def observe_current_asa_selection(self, *, tenant_id, application_project_id):
        """Read one active declaration through this exact original owner."""
        from .configuration_publication import _observe_current_asa_selection

        _require_asa_owner(self)

        async def operation():
            return await _observe_current_asa_selection(
                self, tenant_id=tenant_id, application_project_id=application_project_id
            )

        return await self._invoke(operation)

    async def observe_current_source_capability(
        self, *, domain, request, tenant_id, application_project_id, source_profile_id, corpus_id
    ):
        """Observe active Knowledge declarations; never issue a runtime grant."""
        from ai_support.knowledge.current_source_capability import _observe

        async def operation():
            return await _observe(
                self,
                domain=domain,
                request=request,
                tenant_id=tenant_id,
                application_project_id=application_project_id,
                source_profile_id=source_profile_id,
                corpus_id=corpus_id,
            )

        return await self._invoke(operation)

    async def _verify_case(self, scope, *, selector_bytes, coordination_owner):
        """Private lifecycle entry. No route, database handle or effect callback."""
        from .case_verification import _drive, _Invocation
        from .case_verification_records import CaseVerificationSelector
        from .configuration_publication import _join_lease
        from .configuration_verification import _require_current_policy
        from .coordination import _Coordinator
        from .transport import _SCOPE_KEY, peer_from_scope

        proof = _require_asa_owner(self)
        require(self in _CASE_OWNERS)
        caller, connection, cancel, stop, end, expires = _CASE_OWNERS[self]
        require(caller is asyncio.current_task() and connection is self._opened_connection)
        require(
            cancel is self._cancel
            and stop is self._stop
            and (end, expires) == (self._end, self._expires)
        )
        require(
            type(scope) is dict and scope.get("type") == "http" and scope.get("scheme") == "https"
        )
        leaf = peer_from_scope(scope)
        peer = scope[_SCOPE_KEY]
        require(type(coordination_owner) is _Coordinator)
        selector = CaseVerificationSelector(selector_bytes)
        # Refuse before refreshing an external lease, opening files or referring
        # to component tables on an installation without current authority.
        _require_current_policy()

        async def operation():
            await self._refresh()
            lease = await coordination_owner.publication_lease()
            _join_lease(self, lease)
            task = asyncio.current_task()
            require(task in self._workers and self not in _CASE_INVOCATIONS)
            invocation = _Invocation(
                self,
                proof,
                task,
                connection,
                cancel,
                stop,
                end,
                expires,
                self._lineage.payload_raw,
                peer,
                leaf,
                selector,
                lease,
            )
            _CASE_INVOCATIONS[self] = invocation
            try:
                result = await asyncio.to_thread(_drive, invocation)
                self._local()
                return result
            finally:
                _CASE_INVOCATIONS.pop(self, None)

        return await self._invoke(operation)

    async def observe_budget_accounting(self):
        """Observe retained C10 maxima, without current allocation authority."""
        from .configuration_accounting import _capture

        def capture():
            with self._original_transaction() as connection:
                payload = validate_payload(strict_json(self._lineage.payload_raw))
                deployment = payload["origin"]["identity"]["deployment_id"]
                result = _capture(connection, deployment, self._local)
            return result

        async def operation():
            await self._refresh()
            result = await asyncio.to_thread(capture)
            self._local()
            return result

        return await self._invoke(operation)

    @contextmanager
    def _allocation_inventory_transaction(self):
        from .budget_allocation_inventory import _lock_sources

        self._local()
        require(self._allocation_inventory_connection is None)
        connection = self._opened_connection
        payload = validate_payload(strict_json(self._lineage.payload_raw))
        identity = payload["origin"]["identity"]
        key = identity["deployment_id"], identity["environment_id"]
        started = monotonic()
        with connection.transaction():
            _bounds(connection)
            _owner(connection, payload["binding"])
            self._local()
            lock_schema(connection)
            verify_schema(connection, payload["binding"], payload["schema"])
            self._local()
            connection.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                ("aep.budget.allocation:" + identity["deployment_id"],),
            )
            _lock_sources(connection, self._local)
            self._local()
            lock_platform(connection, key)
            with connection.cursor(row_factory=dict_row) as cursor:
                require(_pair(cursor, payload) == "present")
                _require_unsealed(cursor, key)
            self._local()
            self._allocation_inventory_connection = connection
            try:
                yield connection
                self._local()
                require(monotonic() - started < 10)
            finally:
                self._allocation_inventory_connection = None
        self._local()

    async def observe_budget_allocation_inventory(self):
        """Observe application originals; never enroll or enable current policy."""
        from .budget_allocation_authority import _load
        from .budget_allocation_inventory import _capture

        def capture():
            authority = _load(self)
            with self._allocation_inventory_transaction() as connection:
                result = _capture(connection, original=self, authority=authority, check=self._local)
            authority.recheck()
            return result

        async def operation():
            await self._refresh()
            result = await asyncio.to_thread(capture)
            self._local()
            return result

        return await self._invoke(operation)

    async def compile_current_native_review(
        self,
        *,
        domain,
        request,
        tenant_id,
        application_project_id,
        expected_desired_generation,
        raw_capability_selection,
    ):
        """Compile within private operator custody; never expose a project payload route."""
        from ai_support.native_profiles.current_review import _compile

        async def operation():
            return await _compile(
                self,
                domain=domain,
                request=request,
                tenant_id=tenant_id,
                application_project_id=application_project_id,
                expected_desired_generation=expected_desired_generation,
                raw_capability_selection=raw_capability_selection,
            )

        return await self._invoke(operation)

    async def compile_current_configuration_change(
        self,
        *,
        domain,
        request,
        tenant_id,
        application_project_id,
        expected_desired_generation,
        raw_configuration_change,
    ):
        """Observe private native-only intent; no public draft or persistence grant."""
        from ai_support.native_profiles.current_review import _compile_change

        async def operation():
            return await _compile_change(
                self,
                domain=domain,
                request=request,
                tenant_id=tenant_id,
                application_project_id=application_project_id,
                expected_desired_generation=expected_desired_generation,
                raw_configuration_change=raw_configuration_change,
            )

        return await self._invoke(operation)

    async def create_configuration_change_draft(
        self,
        *,
        domain,
        request,
        tenant_id,
        application_project_id,
        expected_desired_generation,
        raw_configuration_change,
        retry_key,
    ):
        """Compile and retain a private native-only draft under current original custody."""
        from ai_support.native_profiles.change_drafts import CREATE, _save

        async def operation():
            return await _save(
                self,
                domain=domain,
                request=request,
                tenant_id=tenant_id,
                application_project_id=application_project_id,
                expected_desired_generation=expected_desired_generation,
                raw_command=raw_configuration_change,
                retry_key=retry_key,
                operation=CREATE,
            )

        return await self._invoke(operation)

    async def revise_configuration_change_draft(
        self,
        *,
        domain,
        request,
        tenant_id,
        application_project_id,
        expected_desired_generation,
        change_id,
        raw_configuration_change_update,
        retry_key,
    ):
        """Append an exact-CAS draft revision in the original current-base transaction."""
        from ai_support.native_profiles.change_drafts import REVISE, _save

        async def operation():
            return await _save(
                self,
                domain=domain,
                request=request,
                tenant_id=tenant_id,
                application_project_id=application_project_id,
                expected_desired_generation=expected_desired_generation,
                change_id=change_id,
                raw_command=raw_configuration_change_update,
                retry_key=retry_key,
                operation=REVISE,
            )

        return await self._invoke(operation)

    async def read_configuration_change_draft(
        self,
        *,
        domain,
        request,
        tenant_id,
        application_project_id,
        change_id,
        revision=None,
    ):
        """Read one protected historical/current draft under current project authority."""
        from ai_support.native_profiles.change_drafts import _read

        async def operation():
            return await _read(
                self,
                domain=domain,
                request=request,
                tenant_id=tenant_id,
                application_project_id=application_project_id,
                change_id=change_id,
                revision=revision,
            )

        return await self._invoke(operation)

    async def observe_configuration_change_review(
        self,
        *,
        domain,
        request,
        tenant_id,
        application_project_id,
        change_id,
        revision,
        evidence_artifact_id,
    ):
        """Compare exact historical content without attributing approval to a draft."""
        from ai_support.native_profiles.change_reviews import _observe

        async def operation():
            return await _observe(
                self,
                domain=domain,
                request=request,
                tenant_id=tenant_id,
                application_project_id=application_project_id,
                change_id=change_id,
                revision=revision,
                evidence_artifact_id=evidence_artifact_id,
            )

        return await self._invoke(operation)

    async def observe_current_connection_review(
        self,
        *,
        domain,
        request,
        tenant_id,
        application_project_id,
        connection_id,
        raw_connection_enrollment,
    ):
        """Observe current MCP correspondence without enrolling the reservation."""
        from ai_support.credential_connections.current_review import _observe

        async def operation():
            return await _observe(
                self,
                domain=domain,
                request=request,
                tenant_id=tenant_id,
                application_project_id=application_project_id,
                connection_id=connection_id,
                raw_connection_enrollment=raw_connection_enrollment,
            )

        return await self._invoke(operation)

    async def observe_current_native_profile_review(
        self,
        *,
        domain,
        request,
        tenant_id,
        application_project_id,
        integration_profile_id,
        connection_id,
        raw_native_profile_create,
        raw_connection_enrollment,
    ):
        """Observe current native correspondence without enrolling the reservation."""
        from ai_support.native_profiles.current_connection_review import _observe

        async def operation():
            return await _observe(
                self,
                domain=domain,
                request=request,
                tenant_id=tenant_id,
                application_project_id=application_project_id,
                integration_profile_id=integration_profile_id,
                connection_id=connection_id,
                raw_native_profile_create=raw_native_profile_create,
                raw_connection_enrollment=raw_connection_enrollment,
            )

        return await self._invoke(operation)

    async def observe_current_repository_review(
        self,
        *,
        domain,
        request,
        tenant_id,
        application_project_id,
        repository_id,
        raw_repository_binding_create,
        transport_integration_profile_id,
        raw_transport_native_profile_create,
        raw_transport_connection_enrollment,
        provider_integration_profile_id=None,
        raw_provider_native_profile_create=None,
        raw_provider_connection_enrollment=None,
    ):
        """Observe current repository correspondence without granting source access."""
        from ai_support.repositories.current_review import _observe

        async def operation():
            return await _observe(
                self,
                domain=domain,
                request=request,
                tenant_id=tenant_id,
                application_project_id=application_project_id,
                repository_id=repository_id,
                raw_repository_binding_create=raw_repository_binding_create,
                transport_integration_profile_id=transport_integration_profile_id,
                raw_transport_native_profile_create=raw_transport_native_profile_create,
                raw_transport_connection_enrollment=raw_transport_connection_enrollment,
                provider_integration_profile_id=provider_integration_profile_id,
                raw_provider_native_profile_create=raw_provider_native_profile_create,
                raw_provider_connection_enrollment=raw_provider_connection_enrollment,
            )

        return await self._invoke(operation)

    async def observe_current_artifact_destination_review(
        self,
        *,
        domain,
        request,
        tenant_id,
        application_project_id,
        destination_id,
        raw_artifact_destination_create,
        integration_profile_id,
        raw_native_profile_create,
        raw_connection_enrollment,
    ):
        """Observe current artifact correspondence without publication authority."""
        from ai_support.artifact_destinations.current_review import _observe

        async def operation():
            return await _observe(
                self,
                domain=domain,
                request=request,
                tenant_id=tenant_id,
                application_project_id=application_project_id,
                destination_id=destination_id,
                raw_artifact_destination_create=raw_artifact_destination_create,
                integration_profile_id=integration_profile_id,
                raw_native_profile_create=raw_native_profile_create,
                raw_connection_enrollment=raw_connection_enrollment,
            )

        return await self._invoke(operation)

    async def import_configuration(
        self,
        *,
        operation_id,
        review_evidence_id,
        evidence_artifact_id,
        original,
        model_profile_id,
        expected_prior_generation,
        coordination_owner,
    ):
        """Import inert desired state through this actual original connection."""
        from .configuration_publication import _import_revision

        async def operation():
            return await _import_revision(
                self,
                operation_id=operation_id,
                review_evidence_id=review_evidence_id,
                evidence_artifact_id=evidence_artifact_id,
                original=original,
                model_profile_id=model_profile_id,
                expected_prior_generation=expected_prior_generation,
                coordination_owner=coordination_owner,
                cancel_event=self._cancel,
            )

        return await self._invoke(operation)

    async def _invoke(self, operation):
        from .configuration_inputs import PublicationError

        try:
            return await self._run(operation)
        except (
            asyncio.CancelledError,
            PublicationError,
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
            raise ConfigurationDatabaseError() from None

    def _remove_ca(self):
        if self._directory_identity is None:
            return
        if not self._ca_removed and self._ca_identity is not None:
            require(self._identity(self._directory, directory=True) == self._directory_identity)
            path = self._directory / "ca.pem"
            require(self._identity(path) == self._ca_identity)
            if self._ca_complete:
                self._ca()
            # A partial write still has this exact captured inode and no connection.
            path.unlink()
            self._ca_removed = True
        if not self._directory_removed:
            require(self._identity(self._directory, directory=True) == self._directory_identity)
            self._directory.rmdir()
            self._directory_removed = True

    async def _cleanup(self):
        # The concrete task owns all waits even when close() returns pending.
        for task in tuple(self._workers):
            try:
                await asyncio.shield(task)
            except BaseException as error:
                self._lineage.owners.retain(error)
        connection = self._opened_connection
        if connection is not None and not connection.closed:
            try:
                await asyncio.to_thread(connection.close)
            except Exception:
                if not connection.closed:
                    return False
        if connection is not None and not connection.closed:
            return False
        try:
            self._remove_ca()
        except (OSError, ValueError):
            return False
        # Never throw our pending owner into the borrowed context: its inherited
        # cleanup can release witnesses while a retained nested owner is unquiet.
        if self._exit_task is None:
            self._exit_task = asyncio.create_task(self._borrowed.__aexit__(*self._exit_arguments))
        try:
            await asyncio.shield(self._exit_task)
        except (InstallationDatabaseCleanupPending, InstallationJournalCleanupPending) as error:
            self._pending_custody = error.owner
        except BaseException as error:
            self._exit_error = error
            self._pending_custody = self._lineage.owners
        if self._pending_custody is not None:
            try:
                if not await self._pending_custody.close():
                    return False
            except asyncio.CancelledError:
                self._cleanup_cancelled = True
                return False
            except Exception:
                return False
            self._pending_custody = None
        return True

    async def close(self):
        """Invalidate immediately; retain one actual cleanup task until it finishes."""
        from .control_launch_authority import _invalidate_original

        _invalidate_original(self)
        _ASA_OWNERS.pop(self, None)
        self._active = False
        self._stop.set()
        if self._cleanup_task is None or (
            self._cleanup_task.done()
            and not self._cleanup_task.cancelled()
            and self._cleanup_task.exception() is None
            and self._cleanup_task.result() is False
        ):
            self._cleanup_task = asyncio.create_task(self._cleanup())
        try:
            await asyncio.wait_for(asyncio.shield(self._cleanup_task), timeout=5)
        except asyncio.CancelledError:
            self._cleanup_cancelled = True
        except Exception:
            pass
        if not self._cleanup_task.done() or self._cleanup_task.cancelled():
            return False
        if self._cleanup_task.exception() is not None:
            return False
        quiet = self._cleanup_task.result() is True
        if self._cleanup_cancelled and quiet:
            self._cleanup_cancelled = False
            if self._exit_arguments[1] is None:
                raise asyncio.CancelledError
        return quiet


@asynccontextmanager
async def original_configuration_database(
    *,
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
    """Own a finite original connection; no initialization or arbitrary SQL."""
    borrowed = _borrow_original_custody(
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
    lineage = await borrowed.__aenter__()
    owner = _ConfigurationDatabase(lineage, borrowed, private_directory, cancel_event, expires_at)
    consumer_error = None
    try:
        await owner._run(owner._open, connected=False)
        from .control_launch_authority import _register_original

        _register_original(owner)
        _ASA_OWNERS[owner] = _AsaProvenance(
            lineage, os.getpid(), current_thread(), asyncio.get_running_loop()
        )
        _CASE_OWNERS[owner] = (
            asyncio.current_task(),
            owner._opened_connection,
            owner._cancel,
            owner._stop,
            owner._end,
            owner._expires,
        )
        try:
            yield owner
        except BaseException as error:
            consumer_error = error
            raise
        finally:
            _CASE_OWNERS.pop(owner, None)
    except (
        asyncio.CancelledError,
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
        raise ConfigurationDatabaseError() from None
    finally:
        owner._exit_arguments = sys.exc_info()
        if not await owner.close():
            raise InstallationDatabaseCleanupPending(owner) from None
        if owner._exit_error is not None and owner._exit_arguments[1] is None:
            if isinstance(owner._exit_error, asyncio.CancelledError):
                raise asyncio.CancelledError
            raise ConfigurationDatabaseError() from None
