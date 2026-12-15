"""Project-only typed comparisons over supplied private configuration evidence."""

import hashlib
import json
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from tests.unit.test_configuration_change_intent import declared_documents, inputs_for
from tests.unit.test_configuration_references import mcp_documents

from ai_support.contracts import canonical_json
from ai_support.domain import CurrentProjectAuthority
from ai_support.login_freshness import CurrentSession
from ai_support.project_change_permissions import ChangePins, check_project_change

AGENTS = "project.agents.manage"
INTEGRATIONS = "project.integrations.manage"
CREDENTIALS = "project.credentials.manage"
NOW = datetime(2026, 10, 22, 12, tzinfo=UTC)


@pytest.fixture(scope="module")
def original():
    documents = inputs_for(*declared_documents())
    # The declaration fixture duplicates a profile, including its connection.
    intent = json.loads(documents["raw_intent"])
    intent["selection"]["integration_profiles"][1]["connection_id"] = "second-connection"
    return documents["scope"], canonical_json(intent)


def actor(scope, permissions):
    tenant, project, _ = scope
    session = CurrentSession(
        tenant,
        "principal",
        "a" * 64,
        "provider",
        2,
        4,
        "recovery",
        "issuer",
        "subject",
        NOW + timedelta(minutes=10),
    )
    return CurrentProjectAuthority(
        session,
        5,
        6,
        project,
        "active",
        frozenset({"tenant.agent.manage"}),
        frozenset(permissions),
        frozenset({project}),
        "display",
        "tenant",
        "test",
        NOW,
    )


def check(original, candidate, permissions=(), *, current=None, changes=None, prior=None):
    scope, base = original
    if prior is not None:
        base = canonical_json(prior)
    raw = canonical_json(candidate)
    pins = ChangePins(
        scope=scope,
        predecessor_sha256=hashlib.sha256(base).hexdigest(),
        candidate_sha256=hashlib.sha256(raw).hexdigest(),
        actor_id="principal",
        tenant_revision=5,
        project_revision=6,
        principal_revision=4,
        recovery_generation="recovery",
    )
    if changes:
        pins = replace(pins, **changes)
    return check_project_change(
        predecessor=base,
        candidate=raw,
        pins=pins,
        current=actor(scope, permissions) if current is None else current,
        now=NOW,
    )


def edit(original, *changes):
    candidate = json.loads(original[1])
    selection = candidate["selection"]
    for change in changes:
        if change == "agent":
            selection["role_bindings"][0]["max_tool_calls"] += 1
        elif change == "integration":
            selection["integration_profiles"][0]["deadline_seconds"] += 1
        elif change == "connection":
            selection["integration_profiles"][0]["connection_id"] = "different"
        elif change == "endpoint":
            selection["service_bindings"][-1]["endpoint"] = "https://replacement.example.invalid"
        elif change == "scope":
            selection["service_bindings"][-1]["scope_profile_id"] = "new-scope"
        elif change == "credential":
            selection["service_bindings"][-1]["secret_refs"] = []
        else:
            raise AssertionError
    return candidate


@pytest.mark.parametrize(
    ("changes", "required"),
    [
        (("agent",), {AGENTS}),
        (("integration",), {INTEGRATIONS}),
        (("agent", "integration"), {AGENTS, INTEGRATIONS}),
        (("connection",), {INTEGRATIONS, CREDENTIALS}),
        (("endpoint",), {INTEGRATIONS, CREDENTIALS}),
        (("scope",), {INTEGRATIONS, CREDENTIALS}),
        (("credential",), {INTEGRATIONS, CREDENTIALS}),
        (("agent", "connection", "endpoint"), {AGENTS, INTEGRATIONS, CREDENTIALS}),
    ],
)
def test_classify_only_changed_sections_and_require_the_union(original, changes, required):
    candidate = edit(original, *changes)
    before = deepcopy(candidate)
    assert check(original, candidate, required) == frozenset(required)
    for missing in required:
        with pytest.raises(ValueError, match="^Project change denied$"):
            check(original, candidate, required - {missing})
    assert before == candidate


def test_reordering_does_not_hide_a_credential_change_or_reclassify_unchanged_values(original):
    candidate = edit(original)
    candidate["selection"]["service_bindings"].reverse()
    assert check(original, candidate, {INTEGRATIONS}) == {INTEGRATIONS}
    candidate["selection"]["service_bindings"][0]["endpoint"] = "https://changed.example.invalid"
    with pytest.raises(ValueError):
        check(original, candidate, {INTEGRATIONS})
    assert check(original, candidate, {INTEGRATIONS, CREDENTIALS}) == {INTEGRATIONS, CREDENTIALS}


@pytest.mark.parametrize(
    "field",
    [
        "repository_binding_id",
        "environment_id",
        "application_project_id",
        "base_commit_sha",
        "release_manifest_digest",
    ],
)
def test_envelope_is_not_editable_through_selection_permissions(original, field):
    candidate = edit(original, "agent")
    candidate[field] = "f" * len(candidate[field])
    with pytest.raises(ValueError):
        check(original, candidate, {AGENTS, INTEGRATIONS, CREDENTIALS})


@pytest.mark.parametrize("family", ["integration_profiles", "role_bindings", "service_bindings"])
def test_duplicate_identity_in_either_side_is_unclassifiable(original, family):
    prior = edit(original)
    rows = prior["selection"][family]
    dup = deepcopy(rows[0])
    if family == "integration_profiles":
        dup["deadline_seconds"] += 1
    elif family == "role_bindings":
        dup["max_tool_calls"] += 1
    else:
        dup["residency"] = "another"
    rows.append(dup)
    for a, b in [(prior, edit(original, "agent")), (edit(original, "agent"), prior)]:
        with pytest.raises(ValueError):
            check(original, b, {AGENTS, INTEGRATIONS, CREDENTIALS}, prior=a)


@pytest.mark.parametrize(
    "change",
    [
        {"actor_id": "another"},
        {"tenant_revision": 6},
        {"project_revision": 7},
        {"principal_revision": 5},
        {"recovery_generation": "other"},
        {"predecessor_sha256": "0" * 64},
        {"candidate_sha256": "1" * 64},
        {"scope": ("other", "project", "environment")},
    ],
)
def test_stale_or_substituted_authority_cannot_readmit_a_change(original, change):
    with pytest.raises(ValueError):
        check(original, edit(original, "agent"), {AGENTS}, changes=change)


@pytest.mark.parametrize(
    "reason",
    ["suspended", "expired", "governance", "hidden", "different_project", "future", "malformed"],
)
def test_live_session_and_scope_must_match(original, reason):
    current = actor(original[0], {AGENTS})
    if reason == "expired":
        current = replace(current, current_session=replace(current.current_session, expires_at=NOW))
    elif reason == "suspended":
        current = replace(current, access_state="suspended")
    elif reason == "governance":
        current = replace(current, project_permissions=frozenset())
    elif reason == "hidden":
        current = replace(current, visible_projects=frozenset())
    elif reason == "future":
        current = replace(current, identity_validated_at=NOW + timedelta(seconds=1))
    elif reason == "malformed":
        current = replace(current, project_permissions=[AGENTS])
    else:
        current = replace(current, application_project_id="different")
    with pytest.raises(ValueError):
        check(original, edit(original, "agent"), current=current)


def test_no_effect_or_client_supplied_category_claims_are_not_change_authority(original):
    for candidate in [edit(original), edit(original, "agent") | {"permissions": [AGENTS]}]:
        with pytest.raises(ValueError):
            check(original, candidate, {AGENTS, INTEGRATIONS, CREDENTIALS})


@pytest.mark.parametrize("credential", ["secret", "workload", "anonymous"])
@pytest.mark.parametrize("remove", [False, True])
def test_add_and_remove_standalone_binding(original, credential, remove):
    prior = edit(original)
    candidate = deepcopy(prior)
    service = candidate["selection"]["service_bindings"].pop(0)
    if credential != "secret":
        service["secret_refs"] = []
    if credential == "workload":
        service["workload_identity_binding_id"] = "test-identity"
    prior["selection"]["service_bindings"][0] = service
    if not remove:
        prior, candidate = candidate, prior
    required = {INTEGRATIONS}
    if credential != "anonymous":
        required.add(CREDENTIALS)
        with pytest.raises(ValueError):
            check(original, candidate, {INTEGRATIONS}, prior=prior)
    assert check(original, candidate, required, prior=prior) == required


def test_destination_protected_by_an_unchanged_profile_without_a_local_secret(original):
    prior = edit(original, "credential")
    profile = mcp_documents()[0]["spec"]["integration_profiles"][0]
    assert profile["identity_binding"] and profile["auth_profile"] != "none"
    prior["selection"]["integration_profiles"][0] = profile
    candidate = deepcopy(prior)
    candidate["selection"]["service_bindings"][-1]["endpoint"] = "https://changed.example.invalid"
    with pytest.raises(ValueError):
        check(original, candidate, {INTEGRATIONS}, prior=prior)
    required = {INTEGRATIONS, CREDENTIALS}
    assert check(original, candidate, required, prior=prior) == required


def test_residency_metadata_does_not_rebind_a_credential(original):
    candidate = edit(original)
    candidate["selection"]["service_bindings"][-1]["residency"] = "other"
    assert check(original, candidate, {INTEGRATIONS}) == {INTEGRATIONS}


@pytest.mark.parametrize("reason", ["missing", "shared"])
@pytest.mark.parametrize("prior", [True, False])
def test_unresolved_or_conflicting_connection_is_unclassifiable(original, reason, prior):
    value = edit(original, "integration")
    first, second = value["selection"]["integration_profiles"]
    if reason == "missing":
        value["selection"]["service_bindings"].pop()
    else:
        first["connection_id"] = second["connection_id"]
    a, b = (value, edit(original)) if prior else (edit(original), value)
    with pytest.raises(ValueError, match="^Project change denied$"):
        check(original, b, {AGENTS, INTEGRATIONS, CREDENTIALS}, prior=a)


@pytest.mark.parametrize("field", ["tenant_revision", "project_revision", "principal_revision"])
def test_boolean_is_not_a_revision(original, field):
    with pytest.raises(ValueError):
        check(original, edit(original, "agent"), {AGENTS}, changes={field: True})


def test_native_review_namespace_is_not_owned_by_project_comparison(original):
    candidate = edit(original, "agent")
    del candidate["selection"]["native_resource_revisions"]
    with pytest.raises(ValueError):
        check(original, candidate, {AGENTS, INTEGRATIONS, CREDENTIALS})


@pytest.mark.parametrize("scope", [(), ("a", "b"), None, "abc"])
def test_untyped_pins_are_denied_without_disclosure(original, scope):
    with pytest.raises(ValueError, match="^Project change denied$"):
        check(original, edit(original, "agent"), {AGENTS}, changes={"scope": scope})
