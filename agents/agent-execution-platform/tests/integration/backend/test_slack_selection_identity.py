"""Local signed browser login and SQL identity. The Slack link and event are fixtures."""

from datetime import timedelta
from hashlib import sha256

import pytest
from tests.fixtures.grant_predecessor import advance_to_current
from tests.fixtures.project_access import World
from tests.integration import test_human_identity_leases as identities
from tests.integration.backend import test_connection_upgrade as upgrade

from ai_support.cases.contracts import CaseIntakeError
from ai_support.cases.slack_selection import PendingDirectMessage, SelectionContext
from ai_support.contracts import canonical_json, strict_json
from ai_support.db.transaction import tenant_transaction
from ai_support.domain import COOKIE
from ai_support.security import digest

pytestmark = pytest.mark.local_network
database = upgrade.database


def test_pending_dm_checks_current_login_and_lease_across_upgrade(database):
    with World(database) as world:
        protocol = world.protocol
        owner = identities.data_owner(world)
        other_client, other_user = world.login_pending()
        ((lease_id, session, _, _, _, raw),) = identities.originals(world, protocol.person)
        assert session == digest(world.client.cookies.get(COOKIE))
        issued_by = strict_json(raw)
        pending = PendingDirectMessage(
            protocol.tenant,
            "workspace",
            "subject",
            "im",
            "event",
            sha256(b"protected fixture").hexdigest(),
        )
        link = canonical_json(
            {
                "id": "fixture-link",
                "tenant_id": protocol.tenant,
                "user_id": protocol.person,
                "channel": "slack",
                "installation_id": "workspace",
                "channel_user_id": "subject",
                "state": "active",
                "revision": 2,
                "verified_at": issued_by["validated_at"],
                "expires_at": issued_by["expires_at"],
            }
        )
        command = canonical_json({"application_project_id": world.project, "expected_revision": 1})
        before = identities.totals(world)
        with (
            database.connect(runtime=True) as db,
            tenant_transaction(db, tenant_id=protocol.tenant, principal_id=protocol.person),
        ):
            first = SelectionContext.observe(db, owner, pending, link, lease_id)
            issued = first.issued_at
            row = first.issue()
        selection = strict_json(row)
        key = selection["selection_id"]
        assert selection["expires_at"] == (issued + timedelta(minutes=5)).isoformat().replace(
            "+00:00", "Z"
        )
        assert identities.totals(world) == before
        advance_to_current(database, 66)
        with (
            database.connect(runtime=True) as db,
            tenant_transaction(db, tenant_id=protocol.tenant, principal_id=other_user),
        ):
            other = owner.current_project_authority(
                db, protocol.tenant, digest(other_client.cookies.get(COOKIE))
            )
            forwarded = SelectionContext.observe(
                db, owner, pending, link, lease_id, issued_at=issued
            )
            with pytest.raises(CaseIntakeError):
                forwarded.view(row, key, other)
        with (
            database.connect(runtime=True) as db,
            tenant_transaction(db, tenant_id=protocol.tenant, principal_id=protocol.person),
        ):
            actor = owner.current_project_authority(
                db, protocol.tenant, session, world.project, content=True
            )
            context = SelectionContext.observe(db, owner, pending, link, lease_id, issued_at=issued)
            assert strict_json(context.view(row, key, actor))["application_project_id"] is None
            proposed = context.propose(row, key, actor, command)
            assert strict_json(proposed)["application_project_id"] == world.project
            with pytest.raises(CaseIntakeError):
                context.propose(row, key, actor, b'{"expected_revision":1}')
        assert identities.totals(world) == before
        assert database.observe(
            "SELECT count(*) FROM aep.cases WHERE tenant_id=%s",
            (protocol.tenant,),
        ) == [(0,)]
