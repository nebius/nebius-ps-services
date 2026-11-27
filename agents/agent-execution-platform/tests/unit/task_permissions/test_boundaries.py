"""Additional strict timestamp and independent-authority boundary cases."""

from datetime import UTC, datetime

import pytest

from ai_support.task_permissions.records import (
    PURPOSE_AUTHORITY,
    purpose_allowed,
    timestamp,
    validate_authority,
)


@pytest.mark.parametrize(
    "value",
    [
        "2026-02-30T00:00:00Z",
        "2026-11-27T25:00:00Z",
        "2026-11-27T12:00:00+24:00",
        "2026-11-27",
        "2026-11-27T00:00:00",
        "2026-11-27T00:00Z",
        True,
        None,
    ],
)
def test_invalid_calendar_and_offset_values_are_rejected(value):
    with pytest.raises(ValueError):
        timestamp(value)


def test_rfc3339_offsets_represent_the_same_instant():
    assert timestamp("2026-11-27T08:00:00-08:00") == timestamp("2026-11-27T16:00:00Z")


def observation():
    return {
        "revision": 1,
        "expires_at": "2030-01-01T00:00:00Z",
        "case_task_read": False,
        "source_entitled": True,
        "audience_entitled": True,
        "upstream_allows": True,
        "separation_of_duties_satisfied": True,
        **{key: True for key in PURPOSE_AUTHORITY.values()},
        "purposes": list(PURPOSE_AUTHORITY),
        "authentication_evidence_id": "auth-evidence",
        "authority_evidence_id": "delegation-evidence",
    }


@pytest.mark.parametrize(
    "field,value",
    [
        ("source_entitled", 1),
        ("revision", True),
        ("purposes", ["unknown"]),
        ("expires_at", "2030-02-30T00:00:00Z"),
        ("authority_evidence_id", ""),
    ],
)
def test_malformed_current_authority_never_grants(field, value):
    authority = observation()
    authority[field] = value
    with pytest.raises(ValueError):
        validate_authority(authority, datetime(2026, 1, 1, tzinfo=UTC))


@pytest.mark.parametrize("purpose", PURPOSE_AUTHORITY)
def test_purposes_are_independent_and_source_denial_wins(purpose):
    authority = observation()
    validate_authority(authority, datetime(2026, 1, 1, tzinfo=UTC))
    authority[PURPOSE_AUTHORITY[purpose]] = False
    assert not purpose_allowed(authority, purpose)
    assert all(purpose_allowed(authority, other) for other in PURPOSE_AUTHORITY if other != purpose)
    authority["source_entitled"] = False
    assert not any(purpose_allowed(authority, other) for other in PURPOSE_AUTHORITY)
