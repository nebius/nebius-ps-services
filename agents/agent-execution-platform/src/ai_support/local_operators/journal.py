"""Original-locator attachment and finite publication of a local audit prefix.

Published-prefix evidence never establishes complete denial history or recovery
opening. All network work occurs outside the platform transaction guard.
"""

from __future__ import annotations

import hashlib
import re
from contextlib import asynccontextmanager, contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.db.binding import validate_binding, validate_connection
from ai_support.db.pool import DomainPool
from ai_support.deployment_control.registry import _bounds, _owner
from ai_support.s3_io import ObjectStoreBinding, _remaining

from .custody import LocalCustody
from .inputs import (
    PROFILE_BYTES,
    LocalOperatorError,
    RuntimeScope,
    closed,
    protected_read,
    require,
    revision,
    text,
)
from .journal_storage import RECORD_BYTES, JournalStorage, deadline, opaque, version

ZERO = "0" * 64
_OBSERVED = object()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def sha(value):
    require(type(value) is str and re.fullmatch(r"[a-f0-9]{64}", value))
    return value


def shape(value, fields):
    require(type(value) is dict and set(value) == set(fields))
    return value


def _strings(value):
    if type(value) is str:
        require("\x00" not in value)
        value.encode("utf-8", "strict")
    elif type(value) is dict:
        for k, item in value.items():
            _strings(k)
            _strings(item)
    elif type(value) is list:
        for item in value:
            _strings(item)


def document(raw, fields):
    value = closed(raw, set(fields), RECORD_BYTES)
    try:
        _strings(value)
        require(canonical_json(value) == raw)
    except (ValueError, UnicodeError, RecursionError):
        raise LocalOperatorError("Journal record rejected") from None
    return value


def identity(scope):
    return {
        "deployment_id": scope.deployment_id,
        "environment_id": scope.environment_id,
        "recovery_generation": scope.recovery_generation,
    }


def full_scope(scope):
    return {**identity(scope), "profile_sha256": scope.profile_sha256}


def scope_hash(scope):
    return digest(
        canonical_json([scope.deployment_id, scope.environment_id, scope.recovery_generation])
    )


def pin_name(scope):
    value = scope_hash(scope)
    return "aep-local-journal." + value[:32] + "." + value[32:]


@dataclass(frozen=True, slots=True)
class ObjectVersion:
    key: str
    version_id: str
    sha256: str
    bytes: int

    @classmethod
    def parse(cls, value, expected_key):
        shape(value, {"key", "version_id", "sha256", "bytes"})
        require(value["key"] == expected_key and len(expected_key.encode()) <= 1024)
        version(value["version_id"])
        sha(value["sha256"])
        require(type(value["bytes"]) is int and 1 <= value["bytes"] <= RECORD_BYTES)
        return cls(**value)


@dataclass(frozen=True, slots=True)
class JournalBinding:
    raw: bytes
    endpoint: str
    residency: str

    @classmethod
    def from_profile(cls, raw_profile, scope, raw_binding):
        require(
            type(scope) is RuntimeScope
            and type(raw_profile) is bytes
            and len(raw_profile) <= PROFILE_BYTES
        )
        require(digest(raw_profile) == scope.profile_sha256)
        profile = strict_json(raw_profile, max_bytes=PROFILE_BYTES)
        ContractRegistry().validate("DeploymentProfile", profile)
        spec = profile["spec"]
        require(profile["metadata"]["name"] == scope.deployment_id)
        require(spec["namespace_bindings"]["control"] == scope.namespace)
        require(
            any(
                r["environment_id"] == scope.environment_id
                for r in spec["configuration_repositories"]
            )
        )
        value = closed(
            raw_binding,
            {
                "format",
                "service_binding_id",
                "bucket",
                "bucket_kind",
                "region",
                "key_prefix",
                "credential_secret_ref",
                "credential_secret_uid",
                "ca_file",
                "ca_sha256",
            },
        )
        _strings(value)
        require(value["format"] == "aep.local-journal-binding.v1")
        require(value["bucket_kind"] == "regular")
        require(value["service_binding_id"] == spec["recovery"]["journal_binding_id"])
        rows = spec["services"]
        require(len({row["binding_id"] for row in rows}) == len(rows))
        selected = [row for row in rows if row["binding_id"] == value["service_binding_id"]]
        require(len(selected) == 1 and selected[0]["kind"] == "object_storage")
        service = selected[0]
        ref = value["credential_secret_ref"]
        ContractRegistry().validate("SecretRef", ref)
        require(ref in service["secret_refs"] and ref["namespace_ref"] == "control")
        text(value["credential_secret_uid"])
        sha(value["ca_sha256"])
        require(type(value["ca_file"]) is str and Path(value["ca_file"]).is_absolute())
        # Reuse the existing transport's exact scalar/path checks with inert
        # nonsecret placeholders; actual credentials are validated only on borrow.
        ObjectStoreBinding(
            storage_binding_id=value["service_binding_id"],
            endpoint_url=service["endpoint"],
            region=value["region"],
            bucket=value["bucket"],
            namespace=value["key_prefix"],
            access_key_id="unborrowed",
            secret_access_key="unborrowed",
        ).validate()
        require(service["endpoint"].startswith("https://"))
        return cls(canonical_json(value), service["endpoint"], service["residency"])

    def values(self):
        return strict_json(self.raw)

    def head_key(self, scope):
        return self.values()["key_prefix"] + "/local-journal/" + scope_hash(scope) + "/head"

    def entry_key(self, scope, sequence):
        revision(sequence)
        return (
            self.values()["key_prefix"]
            + "/local-journal/"
            + scope_hash(scope)
            + "/entries/"
            + str(sequence)
        )


@dataclass(frozen=True, slots=True)
class InstallationLocator:
    raw: bytes

    @classmethod
    def from_file(cls, path, scope, binding, custody):
        value = closed(
            protected_read(path),
            {
                "format",
                "identity",
                "kubernetes_api_origin",
                "namespace",
                "pin_uid",
                "pin_sha256",
                "genesis_head",
            },
        )
        _strings(value)
        require(value["format"] == "aep.local-journal-installation.v1")
        require(value["identity"] == identity(scope))
        config = custody.resolver._config
        require(value["kubernetes_api_origin"] == config.api_origin)
        require(value["namespace"] == config.namespace == scope.namespace)
        text(value["pin_uid"])
        sha(value["pin_sha256"])
        ObjectVersion.parse(value["genesis_head"], binding.head_key(scope))
        return cls(canonical_json(value))

    def values(self):
        return strict_json(self.raw)


def validate_pin(raw, scope, binding):
    value = document(
        raw,
        {
            "format",
            "identity",
            "initialization_id",
            "profile_sha256",
            "service_binding_id",
            "endpoint",
            "region",
            "bucket",
            "key_prefix",
            "head_key",
        },
    )
    require(value["format"] == "aep.local-journal-initialization.v1")
    require(
        value["identity"] == identity(scope) and value["profile_sha256"] == scope.profile_sha256
    )
    text(value["initialization_id"])
    selected = binding.values()
    for field in ("service_binding_id", "region", "bucket", "key_prefix"):
        require(value[field] == selected[field])
    require(value["endpoint"] == binding.endpoint and value["head_key"] == binding.head_key(scope))
    return value


def validate_record(record, scope, sequence):
    shape(
        record,
        {
            "actor",
            "authority_scope",
            "deployment_id",
            "environment_id",
            "operation",
            "resource_id",
            "outcome",
            "epoch",
            "sequence",
            "occurred_at",
            "replay_facts_version",
            "recovery_generation",
            "replay_facts",
        },
    )
    require(len(canonical_json(record)) <= 4096)
    _strings(record)
    for field in ("actor", "resource_id"):
        text(record[field])
    require(
        record["authority_scope"] == "platform" and record["outcome"] in ("succeeded", "denied")
    )
    require(all(record[k] == v for k, v in identity(scope).items()))
    require(type(record["replay_facts_version"]) is int and record["replay_facts_version"] == 1)
    revision(record["epoch"], zero=True)
    require(revision(record["sequence"]) == sequence)
    parsed = datetime.fromisoformat(text(record["occurred_at"]))
    require(parsed.tzinfo is not None and parsed.utcoffset() is not None)
    facts = record["replay_facts"]
    require(type(facts) is list and len(facts) <= 2)
    subject = {"kind", "operator_id", "enrollment_id"}
    fields = {
        "bootstrap_consumed": subject | {"bootstrap_id", "secret_uid"},
        "disclosure_claimed": subject,
        "enrollment_abandoned": subject,
        "enrollment_committed": subject | {"account_revision", "predecessor_enrollment_id"},
        "totp_consumed": subject | {"counter"},
        "recovery_slot_consumed": subject | {"slot"},
        "operator_disabled": subject | {"account_revision"},
    }
    for fact in facts:
        require(type(fact) is dict and type(fact.get("kind")) is str and fact["kind"] in fields)
        kind = fact["kind"]
        shape(fact, fields[kind])
        for field, value in fact.items():
            if field == "kind":
                continue
            if field in ("account_revision", "counter", "slot"):
                revision(value, zero=field != "account_revision")
                require(field != "slot" or value <= 9)
            elif value is None:
                require(
                    field == "predecessor_enrollment_id"
                    or (kind == "operator_disabled" and field == "enrollment_id")
                )
            else:
                text(value)
    kinds = [f["kind"] for f in facts]
    mapping = {
        "factor.result": [[]],
        "enrollment.custody": [[]],
        "enrollment.prepare": [[], ["bootstrap_consumed"]],
        "enrollment.disclosure_claim": [["disclosure_claimed"]],
        "enrollment.abandon": [["enrollment_abandoned"]],
        "enrollment.confirm": [["enrollment_committed", "totp_consumed"]],
        "session.login": [["totp_consumed"]],
        "session.recovery": [["recovery_slot_consumed"]],
        "operator.disable": [["operator_disabled"]],
    }
    require(type(record["operation"]) is str and record["operation"] in mapping)
    require(kinds in mapping[record["operation"]])
    for fact in facts:
        field = "enrollment_id" if record["operation"].startswith("enrollment.") else "operator_id"
        require(fact[field] == record["resource_id"])
    if len(facts) == 2:
        require(facts[0]["operator_id"] == facts[1]["operator_id"])


def validate_entry(raw, scope, binding, sequence):
    value = document(
        raw,
        {
            "format",
            "scope",
            "sequence",
            "previous_sha256",
            "event_sha256",
            "record",
            "previous_entry",
        },
    )
    require(value["format"] == "aep.local-journal-entry.v1" and value["scope"] == full_scope(scope))
    require(revision(value["sequence"]) == sequence)
    sha(value["previous_sha256"])
    sha(value["event_sha256"])
    validate_record(value["record"], scope, sequence)
    require(
        value["event_sha256"] == digest(canonical_json([value["previous_sha256"], value["record"]]))
    )
    if sequence == 1:
        require(value["previous_entry"] is None and value["previous_sha256"] == ZERO)
    else:
        ObjectVersion.parse(value["previous_entry"], binding.entry_key(scope, sequence - 1))
    return value


def validate_head(raw, scope, binding, pin):
    value = document(
        raw,
        {
            "format",
            "scope",
            "initialization_pin",
            "revision",
            "phase",
            "sequence",
            "event_sha256",
            "entry",
            "freeze_id",
        },
    )
    require(value["format"] == "aep.local-journal-head.v1" and value["scope"] == full_scope(scope))
    require(value["initialization_pin"] == pin)
    revision(value["revision"])
    sequence = revision(value["sequence"], zero=True)
    sha(value["event_sha256"])
    require(value["phase"] in ("publishing", "frozen"))
    require(value["revision"] == sequence + (1 if value["phase"] == "publishing" else 2))
    if sequence == 0:
        require(value["entry"] is None and value["event_sha256"] == ZERO)
    else:
        ObjectVersion.parse(value["entry"], binding.entry_key(scope, sequence))
    if value["phase"] == "publishing":
        require(value["freeze_id"] is None)
    else:
        text(value["freeze_id"])
    return value


@dataclass(frozen=True, slots=True, repr=False)
class ObservedHead:
    raw: bytes
    object_version: ObjectVersion
    etag: str
    _proof: object

    def values(self):
        require(self._proof is _OBSERVED)
        return strict_json(self.raw)

    def record(self):
        return {
            "head": self.values(),
            "object_version": asdict(self.object_version),
            "etag": self.etag,
        }


@dataclass(frozen=True, slots=True)
class PublicationObservation:
    state: str
    local_quiescent: bool
    operation_id: str | None = None
    receipt: bytes | None = None


@dataclass(frozen=True, slots=True)
class FrozenPublishedPrefix:
    scope: bytes
    freeze_id: str
    observed_head: ObservedHead


def _storage_from_material(binding, material, ca):
    """Borrow one exact credential body; retain no material in the returned owner."""
    values = binding.values()
    credentials = closed(material.reveal(), {"access_key_id", "secret_access_key", "session_token"})
    transport = ObjectStoreBinding(
        storage_binding_id=values["service_binding_id"],
        endpoint_url=binding.endpoint,
        region=values["region"],
        bucket=values["bucket"],
        namespace=values["key_prefix"],
        **credentials,
    )
    return JournalStorage(transport, ca, values["ca_sha256"])


class LocalJournal:
    def __init__(
        self,
        scope,
        raw_profile,
        raw_binding,
        installation_file,
        custody,
        *,
        pool=None,
        migration_binding=None,
        migration_url=None,
    ):
        require(type(custody) is LocalCustody)
        self.scope = scope
        self.binding = JournalBinding.from_profile(raw_profile, scope, raw_binding)
        self.custody = custody
        self.locator = InstallationLocator.from_file(
            installation_file, scope, self.binding, custody
        )
        require((pool is None) != (migration_url is None))
        if pool is not None:
            require(type(pool) is DomainPool and migration_binding is None)
            require(pool.binding["database_name"] == "application_db")
            self.db_binding = pool.binding
        else:
            self.db_binding = validate_binding(migration_binding)
            require(self.db_binding["database_name"] == "application_db")
            validate_connection(self.db_binding, migration_url, "migration")
        self.pool, self.migration_url = pool, migration_url
        self._unsettled: list[JournalStorage] = []

    def close(self):
        self._unsettled[:] = [owner for owner in self._unsettled if not owner.close()]
        return not self._unsettled

    @contextmanager
    def _transaction(self, end):
        _remaining(end)
        context = (
            self.pool.connection(timeout=min(5, _remaining(end)))
            if self.pool
            else psycopg.connect(self.migration_url, autocommit=True, connect_timeout=5)
        )
        try:
            with context as connection, connection.transaction():
                original = connection.row_factory
                try:
                    _bounds(connection)
                    if not self.pool:
                        _owner(connection, self.db_binding)
                    connection.row_factory = dict_row
                    connection.execute(
                        "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                        (canonical_json(["aep.local", *self.scope.key()]).decode(),),
                    )
                    anchor = connection.execute(
                        "SELECT recovery_generation FROM aep.local_platforms WHERE deployment_id=%s AND environment_id=%s",
                        self.scope.key(),
                    ).fetchone()
                    require(
                        anchor is not None
                        and anchor["recovery_generation"] == self.scope.recovery_generation
                    )
                    yield connection
                    _remaining(end)
                finally:
                    connection.row_factory = original
        except psycopg.Error:
            raise LocalOperatorError("Journal transaction rejected") from None

    def _pin_record(self, pin):
        return {"pin": pin, "installation": self.locator.values()}

    def _db_pin(self, connection, expected=None):
        row = connection.execute(
            "SELECT record FROM aep.local_journal_pins WHERE deployment_id=%s AND environment_id=%s AND recovery_generation=%s",
            (*self.scope.key(), self.scope.recovery_generation),
        ).fetchone()
        require(row is not None and row["record"]["installation"] == self.locator.values())
        validate_pin(canonical_json(row["record"]["pin"]), self.scope, self.binding)
        require(expected is None or row["record"] == expected)
        return row["record"]

    @asynccontextmanager
    async def _storage(self, expires, end):
        require(not self._unsettled)
        _remaining(end)
        values, locator = self.binding.values(), self.locator.values()
        async with self.custody.observe(
            pin_name(self.scope),
            "initialization.json",
            expected_uid=locator["pin_uid"],
            create=None,
        ) as material:
            pin_raw = material.reveal()
            require(digest(pin_raw) == locator["pin_sha256"])
            pin = validate_pin(pin_raw, self.scope, self.binding)
        _remaining(end)
        ref = values["credential_secret_ref"]
        async with self.custody.observe(
            ref["secret_name"],
            ref["key"],
            expected_uid=values["credential_secret_uid"],
            create=None,
        ) as material:
            ca = protected_read(Path(values["ca_file"]), PROFILE_BYTES)
            storage = _storage_from_material(self.binding, material, ca)
            try:
                self._verified(storage.versioning(expires))
                genesis_version = ObjectVersion.parse(
                    locator["genesis_head"], self.binding.head_key(self.scope)
                )
                genesis_raw, _ = self._exact(storage, genesis_version, expires)
                genesis = validate_head(genesis_raw, self.scope, self.binding, pin)
                require(
                    genesis["sequence"] == 0
                    and genesis["revision"] == 1
                    and genesis["phase"] == "publishing"
                )
                _remaining(end)
                yield storage, pin
            finally:
                self._unsettled.append(storage)
                if storage.close():
                    self._unsettled.remove(storage)

    @staticmethod
    def _verified(observation):
        require(observation.state == "verified" and observation.local_quiescent)
        return observation

    def _exact(self, storage, object_version, expires):
        observed = self._verified(
            storage.get(object_version.key, expires, version_id=object_version.version_id)
        )
        require(observed.raw is not None and observed.version_id == object_version.version_id)
        require(
            len(observed.raw) == object_version.bytes
            and digest(observed.raw) == object_version.sha256
        )
        return observed.raw, observed

    def _head(self, storage, pin, expires):
        observed = self._verified(storage.get(self.binding.head_key(self.scope), expires))
        require(observed.raw is not None)
        head = validate_head(observed.raw, self.scope, self.binding, pin)
        reference = ObjectVersion(
            self.binding.head_key(self.scope),
            version(observed.version_id),
            digest(observed.raw),
            len(observed.raw),
        )
        raw, exact = self._exact(storage, reference, expires)
        require(exact.etag == observed.etag)
        if head["sequence"]:
            entry = self._read_entry(
                storage,
                ObjectVersion.parse(
                    head["entry"], self.binding.entry_key(self.scope, head["sequence"])
                ),
                head["sequence"],
                expires,
            )
            require(entry["event_sha256"] == head["event_sha256"])
        return ObservedHead(raw, reference, opaque(exact.etag), _OBSERVED)

    def _read_entry(self, storage, reference, sequence, expires):
        raw, _ = self._exact(storage, reference, expires)
        value = validate_entry(raw, self.scope, self.binding, sequence)
        if sequence > 1:
            predecessor = ObjectVersion.parse(
                value["previous_entry"], self.binding.entry_key(self.scope, sequence - 1)
            )
            previous, _ = self._exact(storage, predecessor, expires)
            record = validate_entry(previous, self.scope, self.binding, sequence - 1)
            require(record["event_sha256"] == value["previous_sha256"])
        return value

    async def attach_journal(self, expires):
        end = deadline(expires)
        require(self.pool is None)
        with self._transaction(end):
            pass
        async with self._storage(expires, end) as (storage, pin):
            observed = self._head(storage, pin, expires)
            record = self._pin_record(pin)
            with self._transaction(end) as connection:
                connection.execute(
                    "INSERT INTO aep.local_journal_pins(deployment_id,environment_id,recovery_generation,record) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                    (*self.scope.key(), self.scope.recovery_generation, Jsonb(record)),
                )
                self._db_pin(connection, record)
            return observed

    def _source(self, connection, sequence):
        row = connection.execute(
            "SELECT a.sequence,a.previous_sha256,a.event_sha256,a.record FROM aep.local_audit a JOIN aep.local_outbox o USING(deployment_id,environment_id,sequence,event_sha256) WHERE a.deployment_id=%s AND a.environment_id=%s AND a.sequence=%s",
            (*self.scope.key(), sequence),
        ).fetchone()
        require(row is not None)
        validate_record(row["record"], self.scope, sequence)
        require(
            row["event_sha256"] == digest(canonical_json([row["previous_sha256"], row["record"]]))
        )
        return row

    def _claim(self, connection, operation_id, kind, request):
        raw = canonical_json(request)
        require(len(raw) <= RECORD_BYTES)
        row = connection.execute(
            "INSERT INTO aep.local_journal_operations(deployment_id,environment_id,recovery_generation,operation_id,kind,request,request_sha256) VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING operation_id",
            (
                *self.scope.key(),
                self.scope.recovery_generation,
                operation_id,
                kind,
                Jsonb(request),
                digest(raw),
            ),
        ).fetchone()
        return row is not None

    def _settle(self, operation_id, receipt, end):
        with self._transaction(end) as connection:
            self._db_pin(connection)
            row = connection.execute(
                "SELECT kind,request,state,receipt FROM aep.local_journal_operations WHERE deployment_id=%s AND environment_id=%s AND recovery_generation=%s AND operation_id=%s FOR UPDATE",
                (*self.scope.key(), self.scope.recovery_generation, operation_id),
            ).fetchone()
            require(row is not None)
            if row["kind"] == "publish":
                source = self._source(connection, row["request"]["entry"]["sequence"])
                require(source["event_sha256"] == receipt["event_sha256"])
            if row["state"] == "verified":
                require(row["receipt"] == receipt)
            else:
                connection.execute(
                    "UPDATE aep.local_journal_operations SET state='verified',receipt=%s WHERE deployment_id=%s AND environment_id=%s AND recovery_generation=%s AND operation_id=%s",
                    (
                        Jsonb(receipt),
                        *self.scope.key(),
                        self.scope.recovery_generation,
                        operation_id,
                    ),
                )
            if row["kind"] == "publish":
                connection.execute(
                    "UPDATE aep.local_outbox SET external_acknowledgment='verified' WHERE deployment_id=%s AND environment_id=%s AND sequence=%s AND external_acknowledgment='pending'",
                    (*self.scope.key(), receipt["sequence"]),
                )

    async def publish_next(self, expires):
        end = deadline(expires)
        require(self.pool is not None)
        operation_id = None
        try:
            with self._transaction(end) as connection:
                self._db_pin(connection)
            async with self._storage(expires, end) as (storage, pin):
                previous = self._head(storage, pin, expires)
                head = previous.values()
                require(head["phase"] == "publishing")
                sequence = revision(head["sequence"] + 1)
                operation_id = "publish-" + str(sequence)
                with self._transaction(end) as connection:
                    self._db_pin(connection, self._pin_record(pin))
                    row = self._source(connection, sequence)
                    require(row["previous_sha256"] == head["event_sha256"])
                    entry = {
                        "format": "aep.local-journal-entry.v1",
                        "scope": full_scope(self.scope),
                        **row,
                        "previous_entry": head["entry"],
                    }
                    raw = canonical_json(entry)
                    validate_entry(raw, self.scope, self.binding, sequence)
                    require(
                        self._claim(
                            connection,
                            operation_id,
                            "publish",
                            {
                                "entry": entry,
                                "entry_sha256": digest(raw),
                                "entry_bytes": len(raw),
                                "predecessor": previous.record(),
                            },
                        )
                    )
                target_key = self.binding.entry_key(self.scope, sequence)
                put = storage.put(target_key, raw, expires, create=True)
                if put.state == "conflict" and put.local_quiescent:
                    current = self._verified(storage.get(target_key, expires))
                    require(current.raw == raw)
                    entry_version = ObjectVersion(
                        target_key, version(current.version_id), digest(raw), len(raw)
                    )
                else:
                    self._verified(put)
                    entry_version = ObjectVersion(
                        target_key, version(put.version_id), digest(raw), len(raw)
                    )
                self._exact(storage, entry_version, expires)
                target = {
                    **head,
                    "revision": revision(head["revision"] + 1),
                    "sequence": sequence,
                    "event_sha256": entry["event_sha256"],
                    "entry": asdict(entry_version),
                }
                written = storage.put(
                    self.binding.head_key(self.scope),
                    canonical_json(target),
                    expires,
                    etag=previous.etag,
                )
                if written.state == "conflict" and written.local_quiescent:
                    return PublicationObservation("conflict", True, operation_id)
                self._verified(written)
                observed = self._head(storage, pin, expires)
                require(
                    observed.values() == target
                    and observed.object_version.version_id == written.version_id
                )
                receipt = {
                    "scope": full_scope(self.scope),
                    "sequence": sequence,
                    "event_sha256": entry["event_sha256"],
                    "entry": asdict(entry_version),
                    "observed_head": observed.record(),
                }
                self._settle(operation_id, receipt, end)
                return PublicationObservation(
                    "verified", True, operation_id, canonical_json(receipt)
                )
        except (ValueError, TypeError, KeyError, OSError):
            return PublicationObservation("unknown", not self._unsettled, operation_id)

    async def freeze_published(self, expected_head, freeze_id, expires):
        end = deadline(expires)
        require(self.pool is None and type(expected_head) is ObservedHead)
        text(freeze_id)
        expected_head.values()
        operation_id = "freeze-" + digest(canonical_json(freeze_id))
        with self._transaction(end) as connection:
            self._db_pin(connection)
        async with self._storage(expires, end) as (storage, pin):
            previous = self._head(storage, pin, expires)
            require(previous.record() == expected_head.record())
            head = previous.values()
            require(head["phase"] == "publishing")
            target = {
                **head,
                "revision": revision(head["revision"] + 1),
                "phase": "frozen",
                "freeze_id": freeze_id,
            }
            with self._transaction(end) as connection:
                self._db_pin(connection, self._pin_record(pin))
                require(
                    self._claim(
                        connection,
                        operation_id,
                        "freeze",
                        {"head": target, "predecessor": previous.record()},
                    )
                )
            result = storage.put(
                self.binding.head_key(self.scope),
                canonical_json(target),
                expires,
                etag=previous.etag,
            )
            if result.state == "conflict" and result.local_quiescent:
                return PublicationObservation("conflict", True, operation_id)
            if result.state != "verified" or not result.local_quiescent:
                return PublicationObservation("unknown", result.local_quiescent, operation_id)
            observed = self._head(storage, pin, expires)
            require(
                observed.values() == target
                and observed.object_version.version_id == result.version_id
            )
            self._settle(
                operation_id,
                {
                    "scope": full_scope(self.scope),
                    "freeze_id": freeze_id,
                    "observed_head": observed.record(),
                },
                end,
            )
            return FrozenPublishedPrefix(
                canonical_json(full_scope(self.scope)), freeze_id, observed
            )

    async def reconcile_publication(self, operation_id, expires):
        end = deadline(expires)
        text(operation_id)
        with self._transaction(end) as connection:
            self._db_pin(connection)
            row = connection.execute(
                "SELECT kind,request,state,receipt FROM aep.local_journal_operations WHERE deployment_id=%s AND environment_id=%s AND recovery_generation=%s AND operation_id=%s",
                (*self.scope.key(), self.scope.recovery_generation, operation_id),
            ).fetchone()
            require(row is not None and (self.pool is None or row["kind"] == "publish"))
        async with self._storage(expires, end) as (storage, pin):
            observed = self._head(storage, pin, expires)
            head = observed.values()
            request = row["request"]
            if row["kind"] == "freeze":
                require(head == request["head"])
                receipt = {
                    "scope": full_scope(self.scope),
                    "freeze_id": head["freeze_id"],
                    "observed_head": observed.record(),
                }
            else:
                entry = request["entry"]
                require(
                    head["sequence"] == entry["sequence"]
                    and head["event_sha256"] == entry["event_sha256"]
                )
                reference = ObjectVersion.parse(
                    head["entry"], self.binding.entry_key(self.scope, entry["sequence"])
                )
                raw, _ = self._exact(storage, reference, expires)
                require(raw == canonical_json(entry))
                expected = {
                    **request["predecessor"]["head"],
                    "revision": request["predecessor"]["head"]["revision"] + 1,
                    "sequence": entry["sequence"],
                    "event_sha256": entry["event_sha256"],
                    "entry": asdict(reference),
                }
                require(head == expected)
                receipt = {
                    "scope": full_scope(self.scope),
                    "sequence": entry["sequence"],
                    "event_sha256": entry["event_sha256"],
                    "entry": asdict(reference),
                    "observed_head": observed.record(),
                }
            # Reconciliation is read-only, including the database. A verified
            # observation can be retained; no hidden mutation/resend settles it.
            _remaining(end)
            return PublicationObservation("verified", True, operation_id, canonical_json(receipt))

    async def read_verified_entry(self, reference, sequence, expires):
        end = deadline(expires)
        reference = ObjectVersion.parse(reference, self.binding.entry_key(self.scope, sequence))
        with self._transaction(end) as connection:
            self._db_pin(connection)
        async with self._storage(expires, end) as (storage, _):
            result = self._read_entry(storage, reference, sequence, expires)
            _remaining(end)
            return canonical_json(result)
