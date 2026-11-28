"""RFC3339 offset boundaries apply before parsing and throughout review validation."""

from __future__ import annotations

import copy
import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ai_support.task_permissions.records import timestamp, validate_authority, validate_review

PROJECT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location(
    "aep_timestamp_offset_fixture", PROJECT / "tests/fixtures/task_permissions.py"
)
assert spec is not None and spec.loader is not None
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)

INVALID_OFFSETS = ("00:60", "00:99", "23:60", "24:00", "99:00")
VALID_OFFSETS = (("00:00", 0), ("00:59", 59), ("23:00", 1380), ("23:59", 1439))


@pytest.mark.parametrize("sign", ["+", "-"])
@pytest.mark.parametrize("offset", INVALID_OFFSETS)
def test_timestamp_rejects_out_of_range_numeric_offsets(sign, offset):
    with pytest.raises(ValueError, match="Invalid permission timestamp"):
        timestamp(f"2030-01-01T00:00:00{sign}{offset}")


@pytest.mark.parametrize("sign,multiplier", [("+", 1), ("-", -1)])
@pytest.mark.parametrize("offset,minutes", VALID_OFFSETS)
def test_timestamp_preserves_valid_offset_boundaries(sign, multiplier, offset, minutes):
    value = timestamp(f"2030-01-01T00:00:00{sign}{offset}")
    assert value.utcoffset() == timedelta(minutes=multiplier * minutes)
    assert value.astimezone(UTC) == datetime(2030, 1, 1, tzinfo=UTC) - timedelta(
        minutes=multiplier * minutes
    )


@pytest.mark.parametrize("suffix", ["Z", "z", "+00:00", "-00:00"])
def test_timestamp_preserves_fractional_seconds_and_case(suffix):
    assert timestamp(f"2030-01-01t00:00:00.123456{suffix}") == datetime(
        2030, 1, 1, microsecond=123456, tzinfo=UTC
    )


@pytest.mark.parametrize("sign", ["+", "-"])
@pytest.mark.parametrize("offset", INVALID_OFFSETS)
def test_current_authority_rejects_offset_overflow_without_mutation(sign, offset):
    authority = fixture.authority(expires_at=f"2030-01-01T00:00:00{sign}{offset}")
    before = copy.deepcopy(authority)
    with pytest.raises(ValueError):
        validate_authority(authority, datetime(2026, 1, 1, tzinfo=UTC))
    assert authority == before


@pytest.mark.parametrize("purpose", fixture.PURPOSES)
@pytest.mark.parametrize("sign", ["+", "-"])
@pytest.mark.parametrize("offset", INVALID_OFFSETS)
def test_review_rejects_challenge_offset_overflow_without_mutation(purpose, sign, offset):
    review, context = fixture.records()
    challenge = next(row for row in review["approval_challenges"] if row["purpose"] == purpose)
    challenge["expires_at"] = f"2030-01-01T00:00:00{sign}{offset}"
    before = copy.deepcopy((review, context))
    with pytest.raises(ValueError):
        validate_review(
            review,
            binding=context["binding"],
            agent_instance_id=context["agent_instance_id"],
            target_scopes=context["target_scopes"],
            operation_profiles=context["operation_profiles"],
        )
    assert (review, context) == before


@pytest.mark.parametrize("sign", ["+", "-"])
@pytest.mark.parametrize("offset,minutes", VALID_OFFSETS)
def test_review_accepts_neighboring_challenge_offsets_without_mutation(sign, offset, minutes):
    review, context = fixture.records()
    for challenge in review["approval_challenges"]:
        challenge["expires_at"] = f"2030-01-01T00:00:00{sign}{offset}"
    before = copy.deepcopy((review, context))
    assert (
        validate_review(
            review,
            binding=context["binding"],
            agent_instance_id=context["agent_instance_id"],
            target_scopes=context["target_scopes"],
            operation_profiles=context["operation_profiles"],
        )
        is None
    )
    assert (review, context) == before
