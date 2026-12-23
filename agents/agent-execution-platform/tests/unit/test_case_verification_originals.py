"""Proof of derivation and refusal only. No installation or issuer is asserted."""

import pytest
from tests.unit.test_case_verification_records import documents

from ai_support.contracts import canonical_json
from ai_support.deployment_control.configuration_inputs import digest


def test_signed_template_has_no_containing_release_digest():
    from ai_support.deployment_control import case_verification_originals as source

    raw = template()
    assert source._template(canonical_json(raw)) == raw
    for k in (
        "release_manifest_digest",
        "fixture_manifest_sha256",
        "registration_digest",
        "worker_enrollment_sha256",
        "import_sha256",
        "policy_sha256",
        "plan_sha256",
    ):
        with pytest.raises(ValueError):
            source._template(canonical_json({**raw, k: "a" * 64}))


def template():
    return {
        "schema_version": 1,
        "profile": documents()[2]["profile"],
        "kind": "case-fixture-template",
        "artifact_id": "case-template",
        "fixture_manifest_id": "fixture",
        "producer_artifact_id": "producer",
        "worker_registration_id": "worker",
        "observer_workload_id": "observer",
        "observer_sha256": "4" * 64,
        "observer_config_sha256": "5" * 64,
        "deadline_seconds": 60,
        "expires_at": "2026-12-13T12:01:00Z",
        "budget_deadline": "2026-12-13T12:01:00Z",
        "max_tokens": 1,
        "max_model_calls": 1,
        "max_cost_microunits": 0,
    }


def test_membership_is_exact_and_unique():
    from ai_support.deployment_control import case_verification_originals as source

    raw = canonical_json(template())
    entry = {
        "artifact_id": "case-template",
        "digest": digest(raw),
        "kind": "policy",
        "digest_kind": "blob",
    }
    source._member([entry], [entry["digest"]], "case-template", raw)
    for entries in (
        [],
        [entry, entry],
        [{**entry, "kind": "schema"}],
        [{**entry, "digest": "f" * 64}],
    ):
        with pytest.raises(ValueError):
            source._member(entries, [entry["digest"]], "case-template", raw)
    with pytest.raises(ValueError):
        source._member([entry], [], "case-template", raw)


def test_requested_digest_is_comparison_only():
    from ai_support.deployment_control import case_verification_originals as source

    selector, _, fixture, _, _ = documents()
    source._check_fixture(selector, fixture)
    for field in fixture:
        if field in {"temporal_policy_artifact", "installed_release_artifact"}:
            altered = {**fixture[field], "sha256": "d" * 64}
        elif field in {"deadline_seconds", "worker_registration_revision", "schema_version"}:
            altered = fixture[field] + 1
        else:
            altered = "other"
        with pytest.raises(ValueError):
            source._check_fixture(selector, {**fixture, field: altered})


def test_issuer_is_rechecked_after_wait_and_expiry():
    from datetime import timedelta

    from ai_support.deployment_control import case_verification_originals as source
    from ai_support.deployment_control.configuration_inputs import timestamp
    from ai_support.deployment_control.inputs import Leaf

    now = timestamp("2026-12-13T12:00:00Z")
    peer = Leaf("a" * 64, now - timedelta(seconds=30), now + timedelta(seconds=60))

    class Rows:
        def execute(self, statement, args=None):
            if args:
                assert args == (
                    "deployment",
                    "environment",
                    peer.fingerprint,
                    peer.not_before,
                    peer.not_after,
                )
                assert all(
                    k in statement
                    for k in (
                        "service_role='lifecycle-jobs'",
                        "revoked_at IS NULL",
                        "revision=1",
                        "FOR SHARE",
                    )
                )
            else:
                assert statement == "SELECT clock_timestamp()"
            return self

        def fetchall(self):
            return [("id", 1, "worker", now)]

        def fetchone(self):
            return (now,)

    with pytest.raises(ValueError, match="case_issuer_expired"):
        source._current_issuer(Rows(), peer, ("deployment", "environment"))


@pytest.mark.parametrize("mode", ["mutated", "duplicated", "oversize", "unknown"])
def test_immutable_template_rejects_noncanonical_or_unbounded_input(mode):
    from ai_support.deployment_control import case_verification_originals as source

    raw = canonical_json(template())
    if mode == "mutated":
        raw += b" "
    elif mode == "duplicated":
        raw = b'{"schema_version":1,' + raw[1:]
    elif mode == "oversize":
        raw += b" " * source.ORIGINAL_LIMIT
    else:
        raw = canonical_json({**template(), "endpoint": "untrusted"})
    with pytest.raises(ValueError):
        source._template(raw)


@pytest.mark.parametrize("field", ["issuer", "fixture", "registration", "data"])
def test_foreign_original_documents_cannot_write_with_a_connection(field):
    from ai_support.deployment_control import case_verification_originals as source

    with pytest.raises(ValueError, match="case_verification_phase_required"):
        source._retain(object(), {field: documents()[4]})


@pytest.mark.parametrize(
    "key", ["desired_generation", "recovery_generation", "fence", "policy_sha256"]
)
def test_mutated_import_head_cannot_pass_a_second_read(key):
    from ai_support.deployment_control import case_verification_originals as source

    head = {
        "desired_generation": 2,
        "recovery_generation": "recovery",
        "fence": 3,
        "policy_sha256": "c" * 64,
    }
    record = {
        "desired_revision": {"generation": 2},
        "recovery_generation": "recovery",
        "fence": 3,
        "policy_sha256": "c" * 64,
    }
    source._check_import_head(record, head)
    with pytest.raises(ValueError):
        source._check_import_head(record, {**head, key: "changed"})
