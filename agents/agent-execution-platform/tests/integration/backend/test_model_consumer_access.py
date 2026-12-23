"""Ordinary M70 plus unnumbered reader mechanics; no model eligibility claim."""

import copy
import json
import pickle
import time
from dataclasses import FrozenInstanceError

import pytest
from fastapi import HTTPException
from psycopg import sql
from psycopg.errors import CheckViolation, InsufficientPrivilege
from psycopg.types.json import Jsonb
from tests.fixtures.model_consumer_access import ConsumerDatabase
from tests.integration.backend import test_activation_model_preparation as preparations
from tests.integration.backend import test_project_model_configurations as models
from tests.integration.backend.test_agent_drafts import settings
from tests.integration.backend.test_agent_invocations import current
from tests.integration.backend.test_model_gateway import (
    activate_association,
    seed_load,
    update_model,
)
from tests.unit.test_configuration_project_models import synthetic_mapping
from tests.unit.test_model_defaults import selection, update
from tests.unit.test_model_gateway import pending

from ai_support.agents.model_consumer_access import admit_activation_model_consumer
from ai_support.contracts import canonical_json
from ai_support.model_configurations.consumer_access_catalog import verify_schema
from ai_support.model_configurations.consumer_access_sql import (
    _authored_shape,
    _encode,
    _gateway_shapes,
    _inputs,
    _shape,
)

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database():
    owner = ConsumerDatabase()
    with owner:
        yield owner
    assert owner.container_id is None and not owner.volume_ids and owner.temporary is None


@pytest.fixture
def protocol(database, monkeypatch, request):
    yield from preparations.protocol.__wrapped__(database, monkeypatch, request)


def test_current_m70_c5_drift_is_not_accepted(database):
    assert database.predecessor == 70
    with database.connect() as db:
        db.execute("SET LOCAL search_path=pg_catalog")
        db.execute("SAVEPOINT c5_drift")
        db.execute("ALTER TABLE aep.resource_control_budgets DISABLE ROW LEVEL SECURITY")
        try:
            with pytest.raises(ValueError):
                verify_schema(db, database.bindings["application"])
        finally:
            db.execute("ROLLBACK TO SAVEPOINT c5_drift")
        verify_schema(db, database.bindings["application"])


def test_catalog_encoders_and_runtime_helper_denial(database):
    with database.connect() as db:
        db.execute("SET LOCAL search_path=pg_catalog")
        verify_schema(db, database.bindings["application"])
        for value in ("", "ASCII", '"\\\b\t\n\f\r', "é\u2028😀\x7f", "x" * 512):
            assert db.execute("SELECT aep.model_consumer_ascii_json(%s)", (value,)).fetchone()[
                0
            ] == json.dumps(value)
        for tenant, project in (("tenant", "project"), ('tén😀\\"', "proj\u2028\n")):
            expected = json.dumps(("aep.project-agent-defaults.v1", tenant, project))
            assert db.execute(
                "SELECT hashtextextended('[\"aep.project-agent-defaults.v1\", '||aep.model_consumer_ascii_json(%s)||', '||aep.model_consumer_ascii_json(%s)||']',0)=hashtextextended(%s,0)",
                (tenant, project, expected),
            ).fetchone() == (True,)
        mapping = synthetic_mapping()[3]
        mapping["configuration_id"] = 'mé😀\\"\n'
        assert bytes(
            db.execute(
                "SELECT aep.model_consumer_mapping_bytes(%s)", (Jsonb([mapping]),)
            ).fetchone()[0]
        ) == canonical_json([mapping])
        definitions = _inputs()["schemas/domain.schema.json"]["$defs"]
        shape = _authored_shape(definitions["AgentSettings"], definitions)
        shape["properties"]["helpers"] = {"const": []}
        shape["properties"]["scorer_selection"] = {"type": "null"}
        expression = _encode(shape, "value", definitions)
        for temperature in (None, 0, 1.0, 2, 1e-6, 1e-7, 5e-324, 0.30000000000000004):
            authored = settings('mé😀\\"\n')
            authored["model_selection"] = selection()
            authored["model_selection"]["settings"]["temperature"] = temperature
            authored["safeguards"]["max_helpers"] = 0.0
            query = sql.SQL("SELECT {} FROM (SELECT %s::jsonb AS value) source").format(
                sql.SQL(expression)
            )
            assert db.execute(query, (Jsonb(authored),)).fetchone()[0].encode() == canonical_json(
                authored
            )
        oversized = settings()
        oversized["tool_selections"] = [
            {
                "installation_id": "tool",
                "component_id": "component",
                "operation_ids": [],
                "target_scope_ids": [],
                "connection_binding": {
                    "connection_id": "connection",
                    "configuration_revision": 1e30,
                    "principal_binding": "current_user",
                },
            }
        ]
        from ai_support.agents.service import validate_draft
        from ai_support.agents.specialist_contracts import SpecialistContracts
        from ai_support.contracts import ContractRegistry

        ContractRegistry().validate("AgentSettings", oversized)
        with pytest.raises(HTTPException) as error:
            validate_draft(oversized, SpecialistContracts())
        assert error.value.status_code == 422
        # Independently observe JSONB decoding on a bound value. The rejected
        # draft never enters an application table or reaches preparation.
        stored = db.execute("SELECT %s::jsonb", (Jsonb(oversized),)).fetchone()[0]
        assert (
            type(stored["tool_selections"][0]["connection_binding"]["configuration_revision"])
            is int
        )
        with pytest.raises(ValueError):
            canonical_json(stored)
    with database.connect(runtime=True) as db, pytest.raises(InsufficientPrivilege):
        db.execute("SELECT aep.model_consumer_ascii_json('x')")


def test_genuine_invocation_unavailable_inputs_and_detached_copy(protocol):
    value = selection(preparations.model(protocol)["configuration_id"])
    for role in ("root", "reviewer", "verifier"):
        preparations.configured(protocol, role, value)
    identity = preparations.admit(protocol)
    with current(protocol) as authority:
        before = authority.db.execute(
            "SELECT count(*) FROM aep.agent_invocation_originals"
        ).fetchone()
        access = admit_activation_model_consumer(authority, identity)
        facts = access.read_inputs()
        assert [slot["active"] for slot in facts["slots"]] == [
            {"state": "unavailable", "code": "no_active_revision"}
        ] * 3
        facts["slots"][0]["selection"]["configuration_id"] = "modified"
        assert access.read_inputs()["slots"][0]["selection"] == value
        assert (
            authority.db.execute("SELECT count(*) FROM aep.agent_invocation_originals").fetchone()
            == before
        )
        with pytest.raises((TypeError, ValueError)):
            pickle.dumps(access)
        with pytest.raises(FrozenInstanceError):
            access._snapshot_bytes = b"{}"
    with pytest.raises((ValueError, RuntimeError)):
        access.read_inputs()


def test_savepoint_rollback_cannot_reacquire_sentinel(protocol, monkeypatch):
    value = selection(preparations.model(protocol)["configuration_id"])
    preparations.configured(protocol, "root", value)
    identity = preparations.admit(protocol)
    with current(protocol) as authority:
        authority.db.execute("SAVEPOINT access_trial")
        access = admit_activation_model_consumer(authority, identity)
        authority.db.execute("ROLLBACK TO SAVEPOINT access_trial")
        calls = []
        monkeypatch.setattr(type(access._preparation), "recheck", lambda self: calls.append(True))
        with pytest.raises(ValueError):
            access.recheck()
        assert calls == []


def test_private_gateway_shapes_match_canonical_owners_and_refuse_extra_fields(database):
    """Synthetic closed records exercise encoders, not stored provenance or issuance."""
    from ai_support.model_gateway.contracts import command
    from ai_support.model_gateway.publication import publication_record

    publication = pending()
    declaration = synthetic_mapping()[3]
    publication["environment_id"] = declaration["environment_id"]
    publication["mappings"][0]["declaration"] = declaration
    publication_record(canonical_json(publication))
    load = {
        "load_id": "load",
        "load_generation": 1,
        "issued_at": "2026-12-13T00:00:00Z",
        "publication": publication,
    }
    ack = {
        "operation_id": "ack",
        "load_id": "load",
        "load_generation": 1,
        "expected_designation_revision": 1,
        "boot_id": "boot",
        "boot_epoch": 1,
        "loaded_configuration_digest": "a" * 64,
        "loaded_release_manifest_digest": "b" * 64,
        "loaded_mapping_digest": "c" * 64,
        "loaded_runtime_digest": "d" * 64,
    }
    assert command("acknowledge", canonical_json(ack)).record == ack
    definitions = _inputs()["schemas/domain.schema.json"]["$defs"]
    with database.connect() as db:
        for raw, valid in (
            ("{}", True),
            ('{"outer":{"x":1,"x":2}}', False),
            ('{"x":1,"x":2}', False),
            ("[]", False),
            ('{"x":NaN}', False),
        ):
            assert db.execute(
                "SELECT %s::text IS JSON OBJECT WITH UNIQUE KEYS", (raw,)
            ).fetchone() == (valid,)
        for schema, record in zip(_gateway_shapes(), (load, ack), strict=True):
            predicate = _shape(schema, "value", definitions)
            encoder = _encode(schema, "value", definitions)
            query = sql.SQL("SELECT {},{} FROM (SELECT %s::jsonb AS value) source").format(
                sql.SQL(predicate), sql.SQL(encoder)
            )
            valid, rendered = db.execute(query, (Jsonb(record),)).fetchone()
            assert valid and rendered.encode() == canonical_json(record)
            for bad in ({**record, "authority": True}, {**record, "load_generation": 1.0}):
                assert db.execute(query, (Jsonb(bad),)).fetchone()[0] is False
        bad = copy.deepcopy(load)
        bad["publication"]["mappings"][0]["authority"] = True
        predicate = _shape(_gateway_shapes()[0], "value", definitions)
        assert db.execute(
            sql.SQL("SELECT {} FROM (SELECT %s::jsonb AS value) source").format(sql.SQL(predicate)),
            (Jsonb(bad),),
        ).fetchone() == (False,)


def test_default_parent_provenance_no_new_sql_locks_and_direct_scope_refusals(protocol):
    root = preparations.model(protocol)
    review = preparations.model(protocol, "review")
    preparations.configured(protocol, "root", selection(root["configuration_id"]))
    defaults = update()
    defaults["purpose_defaults"]["review"] = selection(review["configuration_id"])
    assert preparations.save_defaults(protocol, defaults).status_code == 200
    identity = preparations.admit(protocol)
    with current(protocol) as authority:
        access = admit_activation_model_consumer(authority, identity)
        assert [s["selection_source"] for s in access.read_inputs()["slots"]] == [
            "configured",
            "purpose_default",
            "parent",
        ]
        locks = "SELECT locktype,database,relation,page,tuple,virtualxid,transactionid::text,classid,objid,objsubid,mode,granted FROM pg_locks WHERE pid=pg_backend_pid() ORDER BY 1,2,3,4,5,6,7,8,9,10,11,12"
        before = authority.db.execute(locks).fetchall()
        query = "SELECT aep.model_consumer_activation_recheck(%s,%s,%s,%s,%s)"
        args = (*access._arguments, access._snapshot_digest)
        authority.db.execute(query, args).fetchone()
        assert authority.db.execute(locks).fetchall() == before
        for index, wrong in (
            (0, "other-tenant"),
            (1, "other-project"),
            (3, "f" * 64),
            (4, "e" * 64),
        ):
            changed = list(args)
            changed[index] = wrong
            with (
                authority.db.transaction(force_rollback=True),
                pytest.raises((CheckViolation, InsufficientPrivilege)),
            ):
                authority.db.execute(query, changed)
        with authority.db.transaction(force_rollback=True), pytest.raises(InsufficientPrivilege):
            authority.db.execute("SELECT * FROM aep.project_model_qualifications")
        with authority.db.transaction(force_rollback=True), pytest.raises(InsufficientPrivilege):
            authority.db.execute(
                sql.SQL("SET ROLE {}").format(
                    sql.Identifier(protocol.database.bindings["application"]["owner_role"])
                )
            )
        assert access.recheck() is access
        authority._duty.cancel_event.set()
        try:
            with pytest.raises(RuntimeError, match="verification_cancelled"):
                access.read_inputs()
        finally:
            authority._duty.cancel_event.clear()


@pytest.mark.parametrize("provider_kind", ["managed", "self_hosted"])
def test_active_predecessor_with_newer_desired_draft_and_corrupt_original(protocol, provider_kind):
    """Explicit fixture associations only; no genuine publication/qualification credit."""
    if provider_kind == "self_hosted":
        connection, _ = models.connection(
            protocol,
            provider_metadata={
                "kind": "self_hosted",
                "locality": "fixture",
                "budget_owner_ref": "fixture",
            },
        )
        created = models.create(protocol, connection["connection_id"], purpose="investigation")
        assert created.status_code == 200
        record = created.json()
    else:
        record = preparations.model(protocol)
    configured = selection(record["configuration_id"])
    for role in ("root", "reviewer", "verifier"):
        preparations.configured(protocol, role, configured)
    revised = models.post(
        protocol,
        protocol.base + "/" + record["configuration_id"] + "/revisions",
        {"expected_revision": 1, "settings": {**record["settings"], "max_output_tokens": 50}},
    )
    assert revised.status_code == 200 and revised.json()["revision"] == 2
    with protocol.database.connect() as db:
        models.scoped(db, protocol)
        load = seed_load(db, protocol, record["configuration_id"])
        activate_association(db, load)
        update_model(db, record["configuration_id"], active=True)
    identity = preparations.admit(protocol)
    with current(protocol) as authority:
        access = admit_activation_model_consumer(authority, identity)
        assert [s["active"] for s in access.read_inputs()["slots"]] == [
            {
                "state": "unavailable",
                "code": "profile_unsupported"
                if provider_kind == "managed"
                else "publication_unavailable",
            }
        ] * 3
        # Same retained active row, not revision2: a corrupted row hash must
        # refuse the whole read instead of becoming publication_unavailable.
        with protocol.database.connect() as db:
            models.scoped(db, protocol)
            db.execute(
                "UPDATE aep.project_model_revisions SET candidate_digest=%s WHERE tenant_id=%s AND application_project_id=%s AND configuration_id=%s AND revision=1",
                ("0" * 64, protocol.tenant, protocol.project, record["configuration_id"]),
            )
        with (
            authority.db.transaction(force_rollback=True),
            pytest.raises(CheckViolation, match="model_consumer_model"),
        ):
            access.recheck()


def test_catalog_drift_refuses_without_repair(database):
    with database.connect() as db:
        db.execute("SET LOCAL search_path=pg_catalog")
        for statement in (
            "ALTER FUNCTION aep.model_consumer_ascii_json(text) VOLATILE",
            "GRANT EXECUTE ON FUNCTION aep.model_consumer_ascii_json(text) TO PUBLIC",
            "CREATE FUNCTION aep.model_consumer_extra() RETURNS int LANGUAGE sql AS 'SELECT 1'",
        ):
            with db.transaction(force_rollback=True):
                db.execute(statement)
                with pytest.raises(ValueError):
                    verify_schema(db, database.bindings["application"])
        verify_schema(db, database.bindings["application"])


def test_custom_role_unicode_whitespace_and_permission_revocation(protocol):
    """Owned fixture role mutations isolate SQL parity; no public role command claim."""
    record = preparations.model(protocol)
    preparations.configured(protocol, "root", selection(record["configuration_id"]))
    models.revoke(protocol, "model-administrator")
    role = {
        "tenant_id": protocol.tenant,
        "role_id": "consumer-reader",
        "name": "Reader",
        "kind": "custom",
        "scope": "project",
        "permissions": ["project.models.read"],
        "revision": 1,
    }
    with protocol.database.connect() as db:
        models.scoped(db, protocol)
        db.execute(
            "INSERT INTO aep.custom_access_roles(tenant_id,role_id,scope,revision,deleted,record,page_key) VALUES (%s,%s,'project',1,false,%s,sha256(convert_to(%s,'UTF8')))",
            (protocol.tenant, role["role_id"], Jsonb(role), role["role_id"]),
        )
        db.execute(
            "INSERT INTO aep.role_assignments VALUES (%s,'consumer-role',%s,%s,%s,1)",
            (protocol.tenant, protocol.group, role["role_id"], protocol.project),
        )
    from ai_support.agents.duty_policy import DutyPolicyError

    identity = preparations.admit(protocol)
    checked = []
    with pytest.raises(DutyPolicyError), current(protocol) as authority:
        access = admit_activation_model_consumer(authority, identity)
        assert "project.models.manage" not in authority._duty.context.authority.project_permissions
        with protocol.database.connect() as db:
            models.scoped(db, protocol)
            malformed = {**role, "name": "\u2003\u0085\u001c", "revision": 2}
            db.execute(
                "UPDATE aep.custom_access_roles SET revision=2,record=%s WHERE tenant_id=%s AND role_id=%s",
                (Jsonb(malformed), protocol.tenant, role["role_id"]),
            )
        with (
            authority.db.transaction(force_rollback=True),
            pytest.raises(InsufficientPrivilege, match="model_consumer_role"),
        ):
            access.recheck()
        checked.append("unicode-name")
        with protocol.database.connect() as db:
            models.scoped(db, protocol)
            restored = {**role, "permissions": [], "revision": 3}
            db.execute(
                "UPDATE aep.custom_access_roles SET revision=3,record=%s WHERE tenant_id=%s AND role_id=%s",
                (Jsonb(restored), protocol.tenant, role["role_id"]),
            )
        with (
            authority.db.transaction(force_rollback=True),
            pytest.raises(InsufficientPrivilege, match="model_consumer_permission"),
        ):
            access.recheck()
        checked.append("permission-removal")
    assert checked == ["unicode-name", "permission-removal"]


def test_fixed_idle_deadline_cannot_renew_snapshot(protocol):
    preparations.configured(
        protocol, "root", selection(preparations.model(protocol)["configuration_id"])
    )
    identity = preparations.admit(protocol)
    with current(protocol) as authority:
        access = admit_activation_model_consumer(authority, identity)
        retained = access._snapshot_bytes
        expiry = access._expires_at
        with protocol.database.connect() as db:
            models.scoped(db, protocol)
            changed = db.execute(
                "UPDATE aep.session_activity SET idle_expires_at=idle_expires_at-interval '1 second' WHERE tenant_id=%s AND session_hash=%s RETURNING idle_expires_at",
                (protocol.tenant, access.read_inputs()["human"]["session_hash"]),
            ).fetchone()[0]
        with (
            authority.db.transaction(force_rollback=True),
            pytest.raises(CheckViolation, match="model_consumer_changed"),
        ):
            access.recheck()
        assert (
            changed is not None
            and access._snapshot_bytes == retained
            and access._expires_at == expiry
        )


def test_session_expiry_refuses_original_transaction(protocol):
    from fastapi import HTTPException

    from ai_support.domain import COOKIE
    from ai_support.security import digest

    preparations.configured(
        protocol, "root", selection(preparations.model(protocol)["configuration_id"])
    )
    session_hash = digest(protocol.root_browser.cookies.get(COOKIE))
    with protocol.database.connect() as db:
        models.scoped(db, protocol)
        expires = db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '4 seconds' WHERE tenant_id=%s AND session_hash=%s RETURNING expires_at",
            (protocol.tenant, session_hash),
        ).fetchone()[0]
        db.execute(
            "UPDATE aep.session_activity SET idle_expires_at=%s WHERE tenant_id=%s AND session_hash=%s",
            (expires, protocol.tenant, session_hash),
        )
    identity = preparations.admit(
        protocol, browser=protocol.root_browser, session=protocol.root_session
    )
    client, result = protocol.client, None
    try:
        protocol.client = protocol.root_browser
        with pytest.raises((ValueError, HTTPException)), current(protocol) as authority:
            result = admit_activation_model_consumer(authority, identity)
            time.sleep(max(0, (expires - authority.fresh()).total_seconds()) + 0.05)
            result.recheck()
        assert result is not None
    finally:
        protocol.client = client
