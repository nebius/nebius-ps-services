"""Fresh-use fences and original authority controls; no historical grant fixture."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from ai_support.model_configurations import qualification_reader as owner


class Row:
    def __init__(self, value):
        self.value = value

    def fetchone(self):
        return self.value


def authority_inputs():
    q = {
        "project_revision": {"tenant_id": "tenant", "requires_credentials_manage": False},
        "authority": {
            "principal_id": "original",
            "principal_revision": 1,
            "authentication_provider_id": "provider",
            "authentication_provider_revision": 2,
            "tenant_revision": 3,
            "project_revision": 4,
            "recovery_generation": "recovery",
        },
    }
    current = SimpleNamespace(
        tenant_authorization_revision=3,
        project_authorization_revision=4,
        current_session=SimpleNamespace(
            principal_id="different-current-publisher", recovery_generation="recovery"
        ),
        project_permissions=["project.models.manage"],
    )
    row = (1, "active", "provider", 2, "active")
    return q, current, row


def test_current_publisher_is_distinct_from_original_probe_session_lifetime():
    q, current, row = authority_inputs()
    seen = []

    def execute(query, args):
        seen.append(query)
        assert args == ("tenant", "original")
        return Row(row)

    owner._original_authority(SimpleNamespace(execute=execute), q, current)
    assert all("sessions" not in query for query in seen)


@pytest.mark.parametrize(
    "change",
    [
        "principal",
        "principal-state",
        "provider",
        "provider-revision",
        "provider-state",
        "tenant",
        "project",
        "recovery",
        "credentials",
        "missing",
    ],
)
def test_original_authority_and_current_fences_fail_closed(change):
    q, current, row = authority_inputs()
    values = list(row)
    if change == "principal":
        values[0] += 1
    elif change == "principal-state":
        values[1] = "suspended"
    elif change == "provider":
        values[2] = "foreign"
    elif change == "provider-revision":
        values[3] += 1
    elif change == "provider-state":
        values[4] = "disabled"
    elif change == "tenant":
        current.tenant_authorization_revision += 1
    elif change == "project":
        current.project_authorization_revision += 1
    elif change == "recovery":
        current.current_session.recovery_generation = "new"
    elif change == "credentials":
        q["project_revision"]["requires_credentials_manage"] = True
    actual = None if change == "missing" else tuple(values)
    with pytest.raises(ValueError):
        owner._original_authority(SimpleNamespace(execute=lambda *_: Row(actual)), q, current)


@pytest.mark.parametrize(
    "offsets,revision,accepted",
    [([-2, -1], 1, True), ([0], 1, False), ([-1, 0], 1, False), ([-2], 2, False)],
)
def test_fresh_use_checks_candidate_and_database_deadline_again_after_authority_wait(
    monkeypatch, offsets, revision, accepted
):
    expiry = datetime(2030, 1, 1, tzinfo=UTC)
    record = {
        "project_revision": {
            "tenant_id": "tenant",
            "application_project_id": "project",
            "configuration_id": "model",
            "revision": 1,
            "environment_id": "environment",
            "candidate_digest": "a" * 64,
            "settings": {},
            "source_pins": {},
        },
        "valid_until": expiry.isoformat(),
    }
    retained = SimpleNamespace(record=record)
    monkeypatch.setattr(owner, "_read_current_qualification", lambda *_args, **_kwargs: retained)
    monkeypatch.setattr(
        owner,
        "lock_model_heads",
        lambda *_: {("tenant", "project", "model"): {"revision": revision}},
    )
    times = iter(expiry + timedelta(seconds=value) for value in offsets)
    monkeypatch.setattr(owner, "_clock", lambda _: next(times))
    guards = []
    monkeypatch.setattr(owner, "lock_project_authorities", lambda *_: guards.append("current"))
    if accepted:
        assert owner._read_model_qualification(object(), admission=object()) is retained
        assert guards == ["current"]
    else:
        with pytest.raises(ValueError):
            owner._read_model_qualification(object(), admission=object())
