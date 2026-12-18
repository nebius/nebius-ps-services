"""Run the six journal writers against captured, inert database calls."""

from types import SimpleNamespace

import pytest
from psycopg.types.json import Jsonb

from ai_support.access import journal
from ai_support.access.knowledge_grant_tail import _project_current_delivery
from ai_support.knowledge.grant_admission_records import _registry, parse_delivery


class Journal:
    def __init__(self):
        self.data = {}
        self.receipts = []
        self.current = 11
        self.membership = (3, None)
        self.copies = 1
        self.reading = False

    def execute(self, sql, args=()):
        if sql.startswith("UPDATE "):
            assert not self.reading
            return SimpleNamespace(fetchone=lambda: (11 if "aep.tenants" in sql else 5,))
        if sql.startswith("INSERT INTO "):
            assert not self.reading
            family = "tenant" if "aep.tenant_access" in sql else "project"
            values = [a.obj for a in args if isinstance(a, Jsonb)]
            if "_audit" in sql:
                self.family = family
                self.data["audit"], self.data["metadata"] = values
            else:
                self.data["outbox" if "_outbox" in sql else "denial"] = values[0]
            return
        assert self.reading and sql.lstrip().startswith("SELECT")
        if "FROM aep.access_audit" in sql:
            meta = self.data["metadata"]
            project = meta.get(
                "application_project_id",
                meta.get("assignment_scope", {}).get("application_project_id"),
            )
            rows = [
                (
                    self.family,
                    project,
                    *(self.data.get(k) for k in ("audit", "metadata", "outbox", "denial")),
                )
            ] * self.copies
        elif "FROM aep.project_provisioning_receipts" in sql:
            rows = self.receipts
        elif "membership_revisions" in sql:
            rows = [self.membership]
        elif "FROM aep.custom_access_roles" in sql:
            assert args == ("t", "r")
            rows = self.roles
        elif "FROM aep.tenants" in sql:
            rows = [(self.current,)]
        else:
            raise AssertionError(sql)
        return SimpleNamespace(fetchall=lambda: rows)

    def read(self):
        self.reading = True
        return parse_delivery(
            _project_current_delivery(self, tenant_id="t", event_id=self.data["audit"]["event_id"])
        )


def _journal(kind):
    db = Journal()
    session = {"tenant_id": "t", "principal_id": "admin"}
    args = db, _registry(), session
    if kind == "catalog":
        journal.tenant_catalog_change(*args, "create_accessgroup", "g", 3)
    elif kind == "session":
        journal.tenant_session_change(*args, "user", 3)
    elif kind in ("principal", "added"):
        journal.tenant_access_change(*args, "g", "user", 3, [], removed=kind == "principal")
    elif kind == "role":
        return _role_journal("update_accessrole", ["project.knowledge.manage"], [])
    elif kind in ("assignment", "project-assignment", "create"):
        journal.tenant_assignment_change(
            *args,
            "create_tenant_role_assignment"
            if kind == "create"
            else "revoke_tenant_role_assignment",
            "a",
            "g",
            "r",
            "p" if kind == "project-assignment" else None,
            3,
            [],
        )
    else:
        op = {
            "suspend": "change_project_lifecycle",
            "membership": "project_set_access_membership",
            "grant": "create_project_role_assignment",
            "delete": "project_delete_accessgroup",
        }[kind]
        journal.access_change(
            *args,
            "p",
            op,
            "p" if kind == "suspend" else "g",
            3,
            removed=kind != "grant",
            users=("user",) if kind == "membership" else (),
        )
    if kind == "added":
        db.membership = (3, 3)
    if kind == "suspend":
        db.receipts = [
            (
                "receipt",
                dict(
                    tenant_id="t",
                    application_project_id="p",
                    receipt_id="receipt",
                    request_digest="f" * 64,
                    requester_id="admin",
                    expected_project_revision=3,
                    expected_authorization_revision=5,
                    state="suspended",
                    bootstrap_assignment_ids=[],
                    blocking_codes=[],
                    operation="suspend",
                ),
            )
        ]
    return db


def _role_journal(operation, before, after, *, prior_scope="project", scope="project"):
    db = Journal()
    previous = None if operation == "create_accessrole" else dict(scope=prior_scope, revision=2)
    deleted = operation == "delete_accessrole"
    role = dict(
        role_id="r",
        tenant_id="t",
        kind="custom",
        name="Operator",
        scope=scope,
        revision=3 if previous else 1,
        permissions=before if deleted else after,
    )
    journal.tenant_role_change(
        db,
        _registry(),
        {"tenant_id": "t", "principal_id": "admin"},
        operation,
        role,
        previous,
        sorted(set(before) ^ set(after)),
        sorted(set(before) - set(after)),
    )
    db.roles = [(role["revision"], role["scope"], deleted, role)]
    return db


@pytest.mark.parametrize(
    "operation,before,after,effect",
    [
        ("create_accessrole", [], ["project.knowledge.manage"], "retain"),
        ("update_accessrole", [], ["project.knowledge.manage"], "retain"),
        ("update_accessrole", ["project.view"], ["project.view"], "retain"),
        ("update_accessrole", ["project.knowledge.manage"], ["project.view"], "fence_tenant"),
        ("delete_accessrole", ["project.knowledge.manage"], [], "fence_tenant"),
        ("delete_accessrole", [], [], "retain"),
    ],
)
def test_current_role_definition_agrees_with_the_journal(operation, before, after, effect):
    assert _role_journal(operation, before, after).read()["effect"] == effect


def test_role_scope_change_evaluates_removals_in_the_previous_scope():
    db = _role_journal("update_accessrole", ["project.knowledge.manage"], [], scope="tenant")
    assert db.read()["effect"] == "fence_tenant"


def test_empty_role_scope_change_does_not_invent_a_denial():
    db = _role_journal("update_accessrole", [], [], prior_scope="tenant")
    assert db.read()["effect"] == "retain"


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "duplicate",
        "foreign",
        "substitute",
        "revision",
        "stale",
        "boolean",
        "tombstone",
        "scope",
        "prior",
        "lost_as_added",
        "retained_as_removed",
        "incomplete_creation",
        "wrong_tombstone",
        "wrong_prior_scope",
    ],
)
def test_matching_role_journals_cannot_replace_the_actual_role(fault):
    key = "project.knowledge.manage"
    if fault == "incomplete_creation":
        db = _role_journal("create_accessrole", [], [])
    elif fault == "wrong_tombstone":
        db = _role_journal("delete_accessrole", [key], [])
    else:
        db = _journal("role")
    revision, scope, deleted, role = db.roles[0]
    meta = db.data["metadata"]
    if fault == "missing":
        db.roles.clear()
    elif fault == "duplicate":
        db.roles *= 2
    elif fault == "foreign":
        role["tenant_id"] = "other"
    elif fault == "substitute":
        role["role_id"] = "other"
    elif fault == "revision":
        role["revision"] += 1
    elif fault == "stale":
        db.roles[0] = (revision + 1, scope, deleted, role)
    elif fault == "boolean":
        meta["previous_role_revision"] = True
    elif fault == "tombstone":
        db.roles[0] = (revision, scope, True, role)
    elif fault == "scope":
        db.roles[0] = (revision, "tenant", deleted, role)
    elif fault == "prior":
        meta["previous_role_revision"] = 1
    elif fault == "wrong_prior_scope":
        meta["previous_role_scope"] = "tenant"
    elif fault == "lost_as_added":
        meta["removed_permissions"] = []
        del db.data["denial"]
    elif fault in ("incomplete_creation", "retained_as_removed"):
        role["permissions"] = [key]
    else:
        role["permissions"] = []
    db.data["outbox"] = db.data["audit"] | meta
    if "denial" in db.data:
        db.data["denial"] = db.data["outbox"]
    with pytest.raises(ValueError):
        db.read()


@pytest.mark.parametrize(
    "kind,effect,project,user",
    [
        ("grant", "retain", "p", None),
        ("delete", "fence_project", "p", None),
        ("membership", "fence_principal", "p", "user"),
        ("suspend", "retain", "p", None),
        ("session", "fence_principal", None, "user"),
        ("principal", "fence_principal", None, "user"),
        ("added", "retain", None, None),
        ("catalog", "retain", None, None),
        ("assignment", "fence_tenant", None, None),
        ("project-assignment", "fence_project", "p", None),
        ("create", "retain", None, None),
        ("role", "fence_tenant", None, None),
    ],
)
def test_original_journals(kind, effect, project, user):
    db = _journal(kind)
    row = db.read()
    assert (row["effect"], row["application_project_id"], row["affected_user_id"]) == (
        effect,
        project,
        user,
    )
    assert (row["suspension_receipt_id"] == "receipt") == (kind == "suspend")
    assert row["event_id"] == db.data["audit"]["event_id"]
    assert row == db.read()


@pytest.mark.parametrize(
    "kind", ["assignment", "session", "membership", "suspend", "delete", "principal", "role"]
)
def test_missing_denial_never_becomes_retain(kind):
    db = _journal(kind)
    del db.data["denial"]
    with pytest.raises(ValueError):
        db.read()


@pytest.mark.parametrize("kind", ["added", "principal", "membership"])
@pytest.mark.parametrize("pair", [(2, None), (2, 2), (3, 4), (True, True)])
def test_tombstone_and_current_membership_must_agree(kind, pair):
    db = _journal(kind)
    db.membership = pair
    with pytest.raises(ValueError):
        db.read()


@pytest.mark.parametrize(
    "fault",
    ["absent", "duplicate", "revision", "wrong_actor", "failed", "bad_id", "blocked", "assignment"],
)
def test_suspension_requires_successful_original_receipt(fault):
    db = _journal("suspend")
    receipt = db.receipts[0][1]
    if fault == "absent":
        db.receipts = []
    elif fault == "duplicate":
        db.receipts *= 2
    else:
        receipt.update(
            {
                "revision": {"expected_authorization_revision": 4},
                "wrong_actor": {"requester_id": "other"},
                "failed": {"state": "failed"},
                "bad_id": {"receipt_id": "other"},
                "blocked": {"blocking_codes": ["revision_conflict"]},
                "assignment": {"bootstrap_assignment_ids": ["g"]},
            }[fault]
        )
    with pytest.raises(ValueError):
        db.read()


@pytest.mark.parametrize(
    "fault",
    [
        "foreign",
        "duplicate",
        "missing",
        "stale",
        "changed",
        "unrecognized",
        "denial",
        "gap",
        "subject",
    ],
)
def test_substitution_denied(fault):
    db = _journal("session")
    if fault == "duplicate":
        db.copies = 2
    elif fault == "missing":
        db.copies = 0
    elif fault == "stale":
        db.current = 12
    elif fault == "changed":
        db.data["outbox"] = {}
    elif fault == "denial":
        db.data["denial"] = {}
    else:
        audit, meta = db.data["audit"], db.data["metadata"]
        if fault == "foreign":
            audit["tenant_id"] = "other"
        if fault == "unrecognized":
            audit["operation"] = "unrecognized"
        if fault == "gap":
            meta["previous_tenant_authorization_revision"] = 8
        if fault == "subject":
            meta["affected_user_id"] = "other"
        db.data["outbox"] = db.data["denial"] = audit | meta
    with pytest.raises(ValueError):
        db.read()
