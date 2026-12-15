"""M49/M50 row setup with real SQL writers. No login, sessions or grants issued."""

from contextlib import contextmanager
from types import SimpleNamespace

from tests.integration.backend.test_agent_drafts import settings
from tests.integration.backend.test_agent_tool_setup import value
from tests.integration.backend.test_workspace_lifecycle_migration import historical_protocol

from ai_support.agents.service import AgentDrafts
from ai_support.agents.tool_setup import AgentToolSetup
from ai_support.contracts import ContractRegistry
from ai_support.db.transaction import tenant_transaction


@contextmanager
def author_transaction(trial):
    with (
        trial.database.connect(runtime=True) as db,
        tenant_transaction(
            db,
            tenant_id=trial.tenant,
            principal_id=trial.person,
            application_project_id=trial.project,
        ),
    ):
        yield db


@contextmanager
def historical_draft(database):
    # The current login requires M62. Use the historical migration fixture's
    # isolated project and principal, never its workspace permission list.
    with historical_protocol(database) as trial:
        scope = {"tenant_id": trial.tenant, "principal_id": trial.person}
        domain = SimpleNamespace(registry=ContractRegistry())
        with author_transaction(trial) as db:
            status, agent, _ = AgentDrafts(db, domain, scope, trial.project).save(
                {"settings": settings()}
            )
            assert status == 201
        yield trial, domain, scope, agent


def write_setup(history):
    trial, domain, scope, agent = history
    with author_transaction(trial) as db:

        def check_scope():
            assert db.execute(
                "SELECT current_setting('aep.tenant_id'),current_setting('aep.project_id'),"
                "current_setting('aep.principal_id')"
            ).fetchone() == (trial.tenant, trial.project, trial.person)

        owner = AgentToolSetup(db, domain, scope, trial.project, agent["agent_definition_id"])
        status, saved, _ = owner.save(value(agent), check_scope)
        assert status == 200 and saved["setup_revision"] == 1
        return saved


def read_setup(history):
    trial, domain, scope, agent = history
    with author_transaction(trial) as db:
        return AgentToolSetup(db, domain, scope, trial.project, agent["agent_definition_id"]).get()
