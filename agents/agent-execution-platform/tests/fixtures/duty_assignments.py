"""Ordinary M66 fixture; explicit identities and genuine HTTPS publications."""

import os
import uuid
from contextlib import contextmanager

import httpx
from tests.fixtures.duty_policy import DutyDatabase
from tests.fixtures.duty_policy import post as policy_post
from tests.fixtures.duty_policy import protocol as policy_protocol
from tests.integration.backend.test_agent_drafts import settings

from ai_support.agents.duty_assignment_schema import verify_schema


class AssignmentDatabase(DutyDatabase):
    def _start(self):
        super()._start()
        with self.connect() as db:
            db.execute("SET LOCAL search_path=pg_catalog")
            verify_schema(db, self.bindings["application"]["runtime_role"])
        assert self.observe("SELECT max(version) FROM aep.application_migrations") == [(66,)]
        assert self.observe("SELECT count(*) FROM aep.duty_assignment_originals") == [(0,)]
        return self


@contextmanager
def author(trial, label):
    person, subject = label + "-" + uuid.uuid4().hex, "subject-" + uuid.uuid4().hex
    with trial.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (trial.tenant,))
        db.execute(
            "INSERT INTO aep.principals(tenant_id,principal_id,identity_provider_id,issuer,subject,email,display_name,access_state,authorization_revision) "
            "SELECT tenant_id,%s,identity_provider_id,issuer,%s,email,%s,'active',1 FROM aep.principals WHERE tenant_id=%s AND principal_id=%s",
            (person, subject, label, trial.tenant, trial.person),
        )
        db.execute(
            "INSERT INTO aep.group_memberships(tenant_id,group_id,user_id,revision) SELECT tenant_id,group_id,%s,1 FROM aep.groups WHERE tenant_id=%s AND application_project_id=%s",
            (person, trial.tenant, trial.project),
        )
    with httpx.Client(
        base_url=trial.origin,
        verify=trial.context,
        follow_redirects=False,
        trust_env=False,
        timeout=15,
    ) as browser:
        assert trial.login(browser=browser, claims={"sub": subject})[0].status_code == 303
        session = browser.get(
            "/v1/session", params={"application_project_id": trial.project}
        ).json()
        assert session["principal_id"] == person
        yield browser, session


def create(trial, browser, session, label):
    response = browser.post(
        trial.agent_base, json={"settings": settings(label)}, headers=trial.headers(session)
    )
    assert response.status_code == 201, response.text
    return response.json()


@contextmanager
def protocol(database):
    trial = None
    pid = None
    try:
        with policy_protocol(database) as trial:
            pid = trial.server.pid
            database.observe_custody("protocol-allocated", pid=pid, directory=str(trial.directory))
            trial.agent_base = f"/v1/tenants/{trial.tenant}/projects/{trial.project}/agents"
            with (
                author(trial, "root") as (root_browser, root_session),
                author(trial, "duty") as (duty_browser, duty_session),
            ):
                trial.root = create(trial, root_browser, root_session, "Root")
                trial.reviewer = create(trial, duty_browser, duty_session, "Reviewer")
                trial.verifier = create(trial, duty_browser, duty_session, "Verifier")
                trial.root_browser, trial.root_session = root_browser, root_session
                trial.duty_browser, trial.duty_session = duty_browser, duty_session
                published = policy_post(trial)
                assert published.status_code == 200, published.text
                trial.policy = published.json()
                trial.assignment_url = (
                    trial.agent_base
                    + "/"
                    + trial.root["agent_definition_id"]
                    + "/mandatory-duty-assignments"
                )
                yield trial
    finally:
        if pid is not None:
            assert trial.server is None and trial.custody is None
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                pass
            else:
                raise RuntimeError("Owned assignment API process remains")
            database.observe_custody("protocol-absence", pid=pid, process_absent=True)


def reference(record):
    return {key: record[key] for key in ("agent_definition_id", "revision", "candidate_digest")}


def body(trial, expected=0):
    return {
        "expected_assignment_revision": expected,
        "root_revision": trial.root["revision"],
        "root_candidate_digest": trial.root["candidate_digest"],
        "expected_policy_publication_id": trial.policy["publication_id"],
        "expected_policy_head_revision": 1,
        "expected_policy_sha256": trial.policy["policy_sha256"],
        "reviewer": reference(trial.reviewer),
        "verifier": reference(trial.verifier),
    }


def post(trial, value=None, *, headers=None, browser=None):
    return (browser or trial.client).post(
        trial.assignment_url,
        json=body(trial) if value is None else value,
        headers=trial.headers(trial.session) if headers is None else headers,
    )


def effects(trial):
    return tuple(
        trial.database.observe(
            "SELECT count(*) FROM aep." + table + " WHERE tenant_id=%s", (trial.tenant,)
        )[0][0]
        for table in (
            "duty_assignment_originals",
            "duty_assignment_heads",
            "idempotency_requests",
            "agent_definitions",
            "agent_definition_heads",
        )
    )
