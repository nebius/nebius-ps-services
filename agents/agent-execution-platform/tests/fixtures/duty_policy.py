"""Declared SQL schema/issuer/grant fixture; approval is only the real HTTP command."""

import base64
import json
import os
from contextlib import contextmanager
from pathlib import Path
from threading import Event

import psycopg
from starlette.requests import Request
from tests.fixtures import foundation

from ai_support.agents.duty_policy import load_duty_policy
from ai_support.agents.duty_policy_records import duty_policy_authority
from ai_support.contracts import ContractRegistry
from ai_support.db.pool import DomainPool
from ai_support.domain import COOKIE, Domain
from ai_support.login_freshness import load_recovery_generation


class DutyDatabase(foundation.DatabaseFixture):
    def observe_custody(self, phase, **details):
        destination = os.environ.get("AEP_DUTY_FIXTURE_EVIDENCE")
        if destination is not None:
            with Path(destination).open("a") as stream:
                stream.write(
                    json.dumps({"phase": phase, "owner": self.owner, **details}, sort_keys=True)
                    + "\n"
                )

    def server_arguments(self):
        self.observe_custody(
            "before-allocation", directory=str(self.directory), image=foundation.POSTGRES_IMAGE
        )
        return super().server_arguments()

    def _start(self):
        super()._start()
        # Non-intervening observation privilege in this disposable instance only.
        # It reveals lock metadata, never grants product/runtime write authority.
        with psycopg.connect(self.admin_url, autocommit=True) as observer_setup:
            observer_setup.execute("GRANT pg_read_all_stats TO aep_fixture_observer")
        self.observe_custody(
            "allocated",
            container_id=self.container_id,
            volume_ids=list(self.volume_ids),
            directory=str(self.directory),
            identity=self.identity,
        )
        if self.migrate_schemas:
            assert self.observe("SELECT count(*) FROM aep.duty_policy_originals") == [(0,)]
            assert self.observe("SELECT count(*) FROM aep.duty_policy_heads") == [(0,)]
        return self

    def close(self):
        directory = None if self.temporary is None else str(self.directory)
        super().close()
        remaining = foundation.docker(
            "container",
            "ls",
            "--all",
            "--filter",
            "label=aep.foundation.owner=" + self.owner,
            "--format",
            "{{.ID}}",
        ).stdout.strip()
        assert not remaining
        assert directory is None or not Path(directory).exists()
        self.observe_custody(
            "independent-absence",
            container_label_absent=True,
            directory_absent=directory is None or not Path(directory).exists(),
        )


@contextmanager
def protocol(database):
    with foundation.ProtocolFixture(database) as result:
        assert result.login()[0].status_code == 303
        session = result.client.get("/v1/session").json()
        created = result.client.post(
            f"/v1/tenants/{result.tenant}/projects",
            json={"display_name": "Duty policy trial"},
            headers=result.headers(session),
        )
        assert created.status_code == 202
        result.project = created.json()["application_project_id"]
        # Explicit synthetic authorization setup is separate from policy publication.
        with database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (result.tenant,))
            db.execute(
                "INSERT INTO aep.role_assignments(tenant_id,assignment_id,group_id,role_id,application_project_id,revision) VALUES (%s,'duty-publisher',%s,'agent-administrator',NULL,1)",
                (result.tenant, result.group),
            )
            db.execute(
                "INSERT INTO aep.role_assignments(tenant_id,assignment_id,group_id,role_id,application_project_id,revision) SELECT tenant_id,'duty-reader',group_id,'project-agent-administrator',application_project_id,1 FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s AND role_id='user'",
                (result.tenant, result.project),
            )
        result.base = f"/v1/tenants/{result.tenant}/projects/{result.project}/agent-administration/mandatory-duty-policy"
        result.session = result.client.get(
            "/v1/session", params={"application_project_id": result.project}
        ).json()
        assert "tenant.agent.manage" in result.session["governance_permissions"]
        assert "project.agents.read" in result.session["project_permissions"]["permissions"]
        yield result


def body(action="publish"):
    return {
        "action": action,
        "expected_head_revision": 0 if action == "publish" else 1,
        "expected_policy_sha256": load_duty_policy().canonical_sha256,
    }


def post(trial, value=None, *, headers=None):
    return trial.client.post(
        trial.base,
        json=body() if value is None else value,
        headers=trial.headers(trial.session) if headers is None else headers,
    )


def effects(trial):
    return tuple(
        trial.database.observe(
            "SELECT count(*) FROM aep." + name + " WHERE tenant_id=%s", (trial.tenant,)
        )[0][0]
        for name in (
            "duty_policy_originals",
            "duty_policy_heads",
            "idempotency_requests",
            "agent_definitions",
            "agent_definition_heads",
        )
    )


@contextmanager
def authority(trial, *, cancel_event=None):
    """Authenticate the actual retained HTTP session in an enclosing product context."""
    settings = json.loads((trial.directory / "server.json").read_bytes())["settings"]
    pool = DomainPool(settings["database_binding"], settings["database_urls"]["application_db"])
    domain = Domain(
        pool,
        ContractRegistry(Path(settings["contracts_dir"])),
        base64.b64decode(settings["session_secret"], validate=True),
        trial.session["contract_identity"],
        load_recovery_generation(Path(settings["recovery_generation_file"])),
    )
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": trial.base,
            "query_string": b"",
            "headers": [(b"cookie", (COOKIE + "=" + trial.client.cookies.get(COOKIE)).encode())],
        }
    )
    pool.open()
    try:
        with domain.session_context(
            request, trial.project, trial.tenant, content=True, activity=False
        ) as context:
            yield duty_policy_authority(
                domain, context, cancel_event=Event() if cancel_event is None else cancel_event
            )
    finally:
        pool.close()
