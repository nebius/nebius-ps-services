"""Authenticated inert drafts across migration, using the existing author fixture."""

from copy import deepcopy

import pytest
from tests.fixtures.grant_predecessor import advance_to_current
from tests.integration.backend import test_agent_drafts as drafts
from tests.integration.backend import test_connection_upgrade as upgrade

from ai_support.contracts import canonical_json

pytestmark = pytest.mark.local_network
database = upgrade.database
protocol = drafts.protocol


def settings():
    value = drafts.settings()
    value["helpers"] = [
        {
            "slot_id": "review-input",
            "agent_definition_id": "fixture-helper",
            "agent_revision": 2,
            "model_selection": {
                "configuration_id": "fixture-selection",
                "caching": None,
                "settings": {
                    "reasoning_effort": None,
                    "temperature": 0.5,
                    "max_output_tokens": 2048,
                },
                "settings_capability_digest": None,
            },
            "safeguards": deepcopy(value["safeguards"]),
            "max_model_calls": 1,
            "max_cost_microunits": 100,
        }
    ]
    return value


def snapshot(protocol):
    return (
        drafts.draft_effects(protocol),
        protocol.database.observe(
            "SELECT revision,active_revision,state FROM aep.agent_definition_heads WHERE tenant_id=%s",
            (protocol.tenant,),
        ),
        protocol.database.observe(
            "SELECT revision,candidate_digest,settings FROM aep.agent_definitions "
            "WHERE tenant_id=%s ORDER BY revision",
            (protocol.tenant,),
        ),
    )


@pytest.mark.parametrize("revision", [False, True])
def test_nested_limits_before_save_and_retained_retry(protocol, revision):
    url = protocol.base
    if revision:
        created = drafts.post(protocol, url, {"settings": drafts.settings()})
        assert created.status_code == 201
        url = created.headers["location"] + "/revisions"
    value = {"settings": settings(), **({"expected_revision": 1} if revision else {})}
    headers = protocol.headers(protocol.session)

    def reject_ambiguous_values():
        before = snapshot(protocol)
        for field in (
            "agent_revision",
            "max_model_calls",
            "max_cost_microunits",
            "max_output_tokens",
            "max_depth",
        ):
            body = deepcopy(value)
            record = body["settings"]["helpers"][0]
            if field == "max_output_tokens":
                record = record["model_selection"]["settings"]
            elif field == "max_depth":
                record = record["safeguards"]
            record[field] = float(record[field])
            assert canonical_json(body) == canonical_json(value)
            response = drafts.post(protocol, url, body, headers)
            assert response.status_code == 422
            assert "location" not in response.headers
            assert snapshot(protocol) == before

    reject_ambiguous_values()
    saved = drafts.post(protocol, url, value, headers)
    assert saved.status_code == (200 if revision else 201)
    assert saved.json()["settings"] == value["settings"]
    assert saved.json()["revision"] == 1 + revision
    prior = snapshot(protocol)
    assert prior[1] == [(1 + revision, None, "draft")]
    advance_to_current(protocol.database, 66)
    reject_ambiguous_values()
    retry = drafts.post(protocol, url, value, headers)
    assert retry.status_code == saved.status_code and retry.json() == saved.json()
    assert retry.content == saved.content
    for name in ("location", "idempotency-key-expires-at"):
        assert retry.headers[name] == saved.headers[name]
    assert snapshot(protocol) == prior


def test_signed_zero_temperature_has_identical_receipt_bytes(protocol):
    value = {"settings": settings()}
    selection = value["settings"]["helpers"][0]["model_selection"]["settings"]
    selection["temperature"] = -0.0
    headers = protocol.headers(protocol.session)
    saved = drafts.post(protocol, protocol.base, value, headers)
    assert saved.status_code == 201
    assert saved.json()["settings"] == value["settings"]
    prior = snapshot(protocol)
    advance_to_current(protocol.database, 66)
    selection["temperature"] = 0.0
    retry = drafts.post(protocol, protocol.base, value, headers)
    assert retry.status_code == saved.status_code
    assert retry.json() == saved.json()
    assert retry.content == saved.content
    for name in ("location", "idempotency-key-expires-at"):
        assert retry.headers[name] == saved.headers[name]
    assert snapshot(protocol) == prior
