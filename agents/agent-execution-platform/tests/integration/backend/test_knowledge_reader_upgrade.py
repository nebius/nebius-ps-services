"""Real signed sessions and ordinary permissions, without any grant writer."""

import pytest
from starlette.exceptions import HTTPException
from tests.fixtures.grant_predecessor import advance_to_current
from tests.fixtures.project_access import World
from tests.integration import test_human_identity_leases as leases
from tests.integration import test_knowledge_grant_human_original as grant
from tests.integration.backend import test_connection_upgrade as upgrade
from tests.integration.backend import test_native_review_compilation as browser
from tests.integration.backend.test_bounded_review_admission import settings

from ai_support.domain import COOKIE, CurrentAuthorityError
from ai_support.human_leases import (
    HumanLeaseError,
    read_browser_original,
    read_corpus_grant_admin_original,
)
from ai_support.knowledge.current_source_capability import _Admission
from ai_support.security import digest

pytestmark = pytest.mark.local_network
database = upgrade.database


def check_metadata_denial(owner, foreign):
    protocol = owner.protocol
    with browser.runtime_pool(protocol) as pool:
        domain, request, _ = browser.invocation(protocol, pool=pool)
        with pool.connection() as connection:
            original = settings(connection)
        with pytest.raises(HTTPException) as denied:
            _Admission.capture(domain, request, protocol.tenant, owner.project)
        assert denied.value.status_code == 403
        with pytest.raises(HTTPException) as hidden:
            _Admission.capture(domain, request, foreign.protocol.tenant, foreign.project)
        assert hidden.value.status_code == 404
        with pool.connection() as connection:
            assert settings(connection) == original


def test_ordinary_project_access_cannot_recover_grant_authority(database):
    with World(database) as world, World(database) as foreign:
        originals = []
        for owner in (world, foreign):
            person = owner.protocol.person
            owner.protocol.project = owner.project
            owner.protocol.session = owner.session
            owner.protocol.base = owner.base
            (original,) = leases.originals(owner, person)
            assert digest(owner.client.cookies.get(COOKIE)) == original[1]
            permissions = owner.current()["project_permissions"]["permissions"]
            assert "project.view" in permissions and "project.knowledge.manage" not in permissions
            originals.append(original)
        assert world.protocol.tenant != foreign.protocol.tenant
        assert world.project != foreign.project
        assert originals[0][1] != originals[1][1]
        for stage in ("predecessor", "current"):
            if stage == "current":
                advance_to_current(database, 66)
            for owner, other, original, swapped in (
                (world, foreign, originals[0], originals[1]),
                (foreign, world, originals[1], originals[0]),
            ):
                person = owner.protocol.person
                before = grant.observe(owner, person, original)
                check_metadata_denial(owner, other)
                assert grant.read(owner, person, original, read_browser_original) == original[5]
                with pytest.raises(HumanLeaseError, match="^unavailable$"):
                    grant.read(owner, person, original, read_corpus_grant_admin_original)
                for reader in (read_browser_original, read_corpus_grant_admin_original):
                    with pytest.raises(CurrentAuthorityError):
                        grant.read(owner, person, swapped, reader)
                assert grant.observe(owner, person, original) == before
