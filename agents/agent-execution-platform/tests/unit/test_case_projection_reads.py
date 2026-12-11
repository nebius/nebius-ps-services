"""Malformed stored snapshots cannot become public Case projections."""

import copy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from ai_support.cases.projections import read_projection
from ai_support.cases.service import Cases
from ai_support.contracts import ContractRegistry, canonical_json


class Database:
    def __init__(self, rows):
        self.rows = rows
        self.queries = []

    def execute(self, query, parameters):
        self.queries.append((query, parameters))
        return self

    def fetchall(self):
        return self.rows


@pytest.fixture
def state():
    fixtures = json.loads(
        (Path(__file__).parents[2] / "docs/contracts/fixtures/domain.json").read_text()
    )["fixtures"]
    initial = copy.deepcopy(
        next(v["value"] for v in fixtures if v["definition"] == "Case" and v["expected_valid"])
    )
    initial.update(run_id=None, investigation_command_id=None)
    projected = {**initial, "projection_version": 3, "updated_at": "2026-12-06T00:00:00Z"}
    command = {"command_id": "original-command", "workflow_binding_id": "original-binding"}
    raw = canonical_json(projected)
    row = [
        1,
        "original-binding",
        "original-command",
        3,
        3,
        projected,
        raw,
        hashlib.sha256(raw).hexdigest(),
    ]
    session = {
        "tenant_id": "tenant-reader",
        "principal_id": "reader",
        "access_state": "active",
        "authorization_revision": 1,
        "expires_at": "2026-12-06T01:00:00Z",
        "project_permissions": {
            "application_project_id": initial["application_project_id"],
            "permissions": ["case.read"],
        },
    }
    return SimpleNamespace(
        initial=initial, command=command, row=row, session=session, registry=ContractRegistry()
    )


def read(state, rows):
    return read_projection(
        Database(rows), state.registry, state.session, state.initial, state.command
    )


def test_exact_committed_snapshot_is_detached_and_uses_one_scoped_read(state):
    db = Database([state.row])
    result = read_projection(db, state.registry, state.session, state.initial, state.command)
    assert result == state.row[5] and result is not state.row[5]
    assert len(db.queries) == 1
    query, parameters = db.queries[0]
    assert query.startswith("SELECT ") and "FOR UPDATE" not in query and "FOR SHARE" not in query
    assert parameters == (
        "tenant-reader",
        state.initial["application_project_id"],
        state.initial["case_id"],
    )
    result["projection_version"] = 100
    assert state.row[5]["projection_version"] == 3 and state.initial["projection_version"] == 0


@pytest.mark.parametrize("head", [False, True])
def test_absent_or_zero_head_retains_initial_without_mutating_it(state, head):
    rows = [] if not head else [[1, "original-binding", "original-command", 0, 0, None, None, None]]
    result = read(state, rows)
    assert result == state.initial and result is not state.initial


@pytest.mark.parametrize(
    "index,value",
    [
        (0, True),
        (0, 2),
        (1, "foreign-binding"),
        (2, "foreign-command"),
        (3, True),
        (3, -1),
        (3, 2**53),
        (4, True),
        (4, 4),
        (5, None),
        (6, None),
        (6, b""),
        (6, b"{}"),
        (6, "text"),
        (7, "0" * 64),
    ],
)
def test_invalid_head_and_canonical_associations_refuse(state, index, value):
    state.row[index] = value
    with pytest.raises((ValueError, TypeError)):
        read(state, [state.row])


@pytest.mark.parametrize(
    "key,value",
    [
        ("case_id", "foreign-case"),
        ("application_project_id", "foreign-project"),
        ("generation", 2),
        ("projection_version", 2),
        ("phase", "unrecognized"),
    ],
)
def test_well_hashed_wrong_projection_cannot_escape_its_scope(state, key, value):
    state.row[5][key] = value
    state.row[6] = canonical_json(state.row[5])
    state.row[7] = hashlib.sha256(state.row[6]).hexdigest()
    with pytest.raises(ValueError):
        read(state, [state.row])


def test_ambiguous_heads_and_zero_head_with_projection_refuse(state):
    with pytest.raises(ValueError):
        read(state, [state.row, state.row])
    state.row[3:5] = [0, 0]
    with pytest.raises(ValueError):
        read(state, [state.row])


def test_current_source_is_rechecked_after_projection_read(state, monkeypatch):
    domain = SimpleNamespace(
        registry=state.registry,
        secret=b"x" * 32,
        recovery=SimpleNamespace(recovery_generation="current-epoch"),
    )
    service = Cases(domain, None)
    monkeypatch.setattr(service, "access", lambda *_: (state.initial, state.command, {}))

    class ExpiredSource:
        def historical_source(self, _payload):
            raise ValueError("Source expired while reading")

    monkeypatch.setattr(service, "authority", lambda *_: ExpiredSource())
    db = Database([state.row])
    with pytest.raises(HTTPException) as error:
        service.get(db, state.session, state.initial["case_id"])
    assert error.value.status_code == 404 and len(db.queries) == 1
