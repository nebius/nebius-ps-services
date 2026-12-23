"""Prepared native Human-reader controls; fixture setup is not grant/runtime authority.

These tests require the existing signed-login/local PostgreSQL fixture. Source
preparation alone does not qualify their execution or a corpus-grant write.
"""

import pytest
from tests.integration import test_custom_access_roles as roles
from tests.integration import test_human_identity_leases as leases
from tests.integration import test_tenant_group_membership as membership
from tests.integration import test_tenant_role_assignments as assignments

from ai_support.db.transaction import tenant_transaction
from ai_support.domain import CurrentAuthorityError
from ai_support.human_leases import (
    HumanLeaseError,
    read_browser_original,
    read_corpus_grant_admin_original,
)

pytestmark = pytest.mark.local_network
database = membership.database
world = membership.world


def manager(world, *, manage=True):
    """Finish signed login, declared group setup and ordinary role APIs before trial."""
    client, user = world.login_pending()
    group = membership.seed_group(world, users=[user])
    permissions = ["project.view"] + (["project.knowledge.manage"] if manage else [])
    role = membership.checked(roles.create(world, permissions=permissions), "AccessRole")
    membership.checked(
        assignments.grant(world, group, role["role_id"], world.project), "AccessRoleAssignment"
    )
    current = world.current(client)
    assert current["access_state"] == "active"
    assert ("project.knowledge.manage" in current["project_permissions"]["permissions"]) is manage
    original = leases.originals(world, user)[-1]
    return client, user, role, original


def observe(world, user, original):
    return {
        "activity": world.database.observe(
            "SELECT session_hash,idle_expires_at FROM aep.session_activity "
            "WHERE tenant_id=%s AND session_hash=%s",
            (world.protocol.tenant, original[1]),
        ),
        "originals": leases.originals(world, user),
        "totals": leases.totals(world),
    }


def read(world, user, original, reader):
    with (
        world.database.connect(runtime=True) as db,
        tenant_transaction(
            db,
            tenant_id=world.protocol.tenant,
            principal_id=user,
            application_project_id=world.project,
        ),
    ):
        return reader(
            db,
            leases.data_owner(world),
            original_session_hash=original[1],
            application_project_id=world.project,
        )


@pytest.mark.parametrize("suspended", [False, True])
def test_manager_metadata_original_preserves_content_suspension_and_activity(world, suspended):
    _, user, _, original = manager(world)
    if suspended:
        # Declared fixture prerequisite, not proof of the project lifecycle API.
        with world.database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
            db.execute("SELECT set_config('aep.application_project_id',%s,true)", (world.project,))
            db.execute(
                "UPDATE aep.access_projects SET record=jsonb_set(record,'{status}','\"suspended\"') "
                "WHERE tenant_id=%s AND application_project_id=%s",
                (world.protocol.tenant, world.project),
            )
    before = observe(world, user, original)
    assert before["activity"]
    assert read(world, user, original, read_corpus_grant_admin_original) == original[5]
    if suspended:
        with pytest.raises(CurrentAuthorityError) as caught:
            read(world, user, original, read_browser_original)
        assert caught.value.outcome == "denied" and caught.value.status == 403
    else:
        assert read(world, user, original, read_browser_original) == original[5]
    assert read(world, user, original, read_corpus_grant_admin_original) == original[5]
    assert observe(world, user, original) == before


def test_content_reader_does_not_imply_explicit_management_permission(world):
    _, user, _, original = manager(world, manage=False)
    before = observe(world, user, original)
    assert read(world, user, original, read_browser_original) == original[5]
    with pytest.raises(HumanLeaseError, match="^unavailable$"):
        read(world, user, original, read_corpus_grant_admin_original)
    assert observe(world, user, original) == before


def test_current_permission_removal_refuses_same_retained_original(world):
    _, user, role, original = manager(world)
    assert read(world, user, original, read_corpus_grant_admin_original) == original[5]
    membership.checked(roles.update(world, role, permissions=["project.view"]), "AccessRole")
    before = observe(world, user, original)
    with pytest.raises(HumanLeaseError, match="^unavailable$"):
        read(world, user, original, read_corpus_grant_admin_original)
    assert read(world, user, original, read_browser_original) == original[5]
    assert observe(world, user, original) == before


@pytest.mark.parametrize("fault", ["suspended", "inactive_provider", "logout", "idle_expired"])
def test_current_session_principal_provider_and_idle_refusal_cannot_renew_activity(world, fault):
    client, user, _, original = manager(world)
    if fault in {"suspended", "inactive_provider"}:
        # Existing explicit fixture control, not proof of a revocation API.
        membership.disable_principal(world, user, fault)
    elif fault == "logout":
        headers = world.headers(client)
        assert client.post("/auth/logout", headers=headers).status_code == 303
    else:
        with world.database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
            db.execute(
                "UPDATE aep.session_activity SET idle_expires_at=clock_timestamp() "
                "WHERE tenant_id=%s AND session_hash=%s",
                (world.protocol.tenant, original[1]),
            )
    before = observe(world, user, original)
    with pytest.raises(CurrentAuthorityError) as caught:
        read(world, user, original, read_corpus_grant_admin_original)
    assert caught.value.outcome == ("expired" if fault == "idle_expired" else "denied")
    assert observe(world, user, original) == before
