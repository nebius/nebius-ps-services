"""Actual original DB admission refusal until an active publication exists.

Uses the ordinary signed-wheel/installation owners. No activation row is seeded
or verifier replaced. The known M39 catalog blocker prevents qualification of
this suite until its owning migration repair is accepted.
"""

import asyncio

import pytest
from tests.fixtures.configuration_import import ImportPeer
from tests.integration.backend import test_native_review_compilation as human
from tests.integration.test_configuration_database import connections as connections
from tests.integration.test_configuration_database import objects as objects
from tests.integration.test_configuration_database import opened, provision
from tests.integration.test_configuration_database import package_resources as package_resources
from tests.integration.test_configuration_database import trial as trial
from tests.integration.test_configuration_database import verifier as verifier
from tests.integration.test_current_native_review import import_desired, review_protocol
from tests.unit.test_installation_preview import (
    current_package_resources as current_package_resources,
)

pytestmark = pytest.mark.local_network


def test_original_owner_and_native_permission_do_not_imply_knowledge_access(
    trial, connections, monkeypatch
):
    """The existing native administrator has no implicit knowledge.manage grant."""
    from fastapi import HTTPException

    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    with review_protocol(
        trial.database, environment_id=trial.journal.original.expected_environment_id
    ) as protocol:
        domain, request, _ = human.invocation(protocol, pool=protocol.review_pool)

        async def run():
            async with opened(trial, root, connections) as (owner, values):
                await import_desired(trial, peer, owner, values)
                with pytest.raises(HTTPException) as error:
                    await owner.observe_current_source_capability(
                        domain=domain,
                        request=request,
                        tenant_id=protocol.tenant,
                        application_project_id=protocol.project,
                        source_profile_id="unpublished-source",
                        corpus_id="unpublished-corpus",
                    )
                assert error.value.status_code == 403

        asyncio.run(run())
