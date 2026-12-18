"""Draft test inputs and independent observations; never draft/import writers."""

from __future__ import annotations

import pickle

from tests.fixtures.current_configuration_intent import intent
from tests.integration.test_current_native_review import draft_history
from tests.integration.test_original_journal_observation import snapshot

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.configuration_inputs import digest

TABLES = (
    "project_configuration_change_heads",
    "project_configuration_change_revisions",
    "idempotency_requests",
    "access_audit",
    "access_outbox",
)


def arguments_for(protocol, environment, original):
    arguments, bindings, configurations = draft_history(protocol, environment)
    del arguments["raw_capability_selection"]
    arguments["raw_configuration_change"] = intent(
        original, project_id=protocol.project, bindings=bindings
    )
    arguments["retry_key"] = "configuration-draft-create-01"
    return arguments, bindings, configurations


def read_arguments(arguments, change_id, *, revision=None):
    return {
        key: arguments[key] for key in ("domain", "request", "tenant_id", "application_project_id")
    } | {"change_id": change_id, "revision": revision}


def revision_arguments(arguments, record, raw_intent, *, retry_key="configuration-draft-revise-01"):
    return {key: value for key, value in arguments.items() if key != "raw_configuration_change"} | {
        "change_id": record["change_id"],
        "retry_key": retry_key,
        "raw_configuration_change_update": canonical_json(
            {"expected_revision": record["revision"], "candidate": strict_json(raw_intent)}
        ),
    }


def counts(trial):
    return tuple(
        trial.database.observe("SELECT count(*) FROM aep." + name)[0][0] for name in TABLES
    )


def unchanged(trial, root):
    """Read all application tables and retained original lineage without writes."""
    return snapshot(trial, root)


def assert_only_draft_effects(before, after):
    """No installation, desired-import or unrelated application changes."""
    before_rows, after_rows = before["all_application_rows"], after["all_application_rows"]
    assert set(before_rows) == set(after_rows)
    assert all(before_rows[name] == after_rows[name] for name in before_rows if name not in TABLES)
    assert {key: value for key, value in before.items() if key != "all_application_rows"} == {
        key: value for key, value in after.items() if key != "all_application_rows"
    }


def assert_stored(result, arguments, *, revision, imported_digest):
    record = strict_json(result.record_bytes, max_bytes=2 * 1024**2)
    arguments["domain"].registry.validate("ConfigurationChange", record)
    assert canonical_json(record) == result.record_bytes
    assert result.intent_bytes == arguments["raw_configuration_change"]
    assert record["candidate"] == strict_json(result.intent_bytes)
    assert record["candidate_digest"] == digest(result.intent_bytes)
    assert record["configuration_digest"] == digest(result.payload_bytes)
    assert record["revision"] == revision
    assert record["status"] == "draft" and record["review_request_ref"] is None
    assert record["tenant_id"] == arguments["tenant_id"]
    assert record["application_project_id"] == arguments["application_project_id"]
    assert result.qualified_for_runtime is False
    assert result.metadata.document["import_receipt_sha256"] == imported_digest
    assert result.metadata.metadata_sha256 == digest(result.metadata.metadata_bytes)
    assert "redacted" in repr(result).lower()
    try:
        pickle.dumps(result)
    except TypeError:
        pass
    else:
        raise AssertionError("Protected draft result was serializable")
    document = result.metadata.document
    document["status"] = "changed"
    assert result.metadata.document["status"] == "draft"
    return record


def shared_records(trial, operation_prefix="private.configuration_change."):
    receipts = trial.database.observe(
        "SELECT status,response,location FROM aep.idempotency_requests WHERE operation LIKE %s "
        "ORDER BY retry_key",
        (operation_prefix + "%",),
    )
    for status, response, location in receipts:
        assert type(status) is int and status == 200
        assert set(response) == {
            "version",
            "change_id",
            "revision",
            "candidate_digest",
            "configuration_digest",
        }
        assert location.startswith("urn:aep:private:configuration-change:")
    return receipts
