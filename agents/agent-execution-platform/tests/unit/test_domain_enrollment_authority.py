"""Closed purpose syntax controls; fixtures confer no authentic custody."""

import asyncio
import inspect
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta
from threading import Event

import pytest
from tests.fixtures.domain_enrollment import authority

from ai_support.contracts import canonical_json
from ai_support.deployment_control.domain_enrollment_authority import (
    AUTHORITY_FIELDS,
    FILES,
    EnrollmentAuthorityRecord,
    _load,
    parse_authority,
)
from ai_support.domain_budgets.enrollment_records import EnrollmentError


@pytest.mark.parametrize("domain", tuple(FILES))
def test_detached_record_is_canonical_and_immutable(domain):
    purpose = authority(domain)
    raw = purpose.canonical_bytes
    changed = purpose.record
    changed["identity"]["environment_id"] = "changed"
    assert purpose.record["identity"]["environment_id"] == "environment"
    assert parse_authority(raw)["domain"] == domain
    assert not hasattr(purpose, "execute") and not hasattr(purpose, "recheck")
    with pytest.raises(FrozenInstanceError):
        purpose.canonical_bytes = raw + b" "


@pytest.mark.parametrize("field", AUTHORITY_FIELDS)
@pytest.mark.parametrize("replacement", (None, True, 1, 1.0, [], {}))
def test_each_authority_field_is_strictly_typed(field, replacement):
    value = authority().record
    value[field] = replacement
    with pytest.raises(EnrollmentError):
        EnrollmentAuthorityRecord(canonical_json(value))


@pytest.mark.parametrize("field", AUTHORITY_FIELDS)
def test_every_field_is_required_and_extra_fields_refuse(field):
    value = authority().record
    del value[field]
    with pytest.raises(EnrollmentError):
        EnrollmentAuthorityRecord(canonical_json(value))
    value = authority().record | {field + "_other": "extra"}
    with pytest.raises(EnrollmentError):
        EnrollmentAuthorityRecord(canonical_json(value))


@pytest.mark.parametrize(
    "field,value",
    (
        ("domain", "application"),
        ("domain", "other_db"),
        ("purpose", "configuration-verification-v1"),
        ("format", "aep.enrollment.v1"),
        ("authority_id", ""),
        ("enrollment_id", "x" * 513),
        ("window_id", "a\x00b"),
        ("window_start", "2026-02-30T00:00:00.000000Z"),
        ("window_start", "2026-01-01T24:00:00.000000Z"),
        ("window_start", "2026-01-01T00:00:00Z"),
        ("window_start", "2026-01-01T00:00:00.000000+00:00"),
        ("window_start", "2027-01-01T00:00:00.000000Z"),
        ("window_end", "2025-01-01T00:00:00.000000Z"),
        ("binding_sha256", "A" * 64),
        ("journal_pin_sha256", "a" * 63),
        ("installation_operation_id", "00000000-0000-0000-0000-00000000000A"),
        ("installation_operation_id", "enroll-operation"),
    ),
)
def test_authority_refuses_aliases_bad_calendars_and_bounds(field, value):
    record = authority().record | {field: value}
    with pytest.raises(EnrollmentError):
        EnrollmentAuthorityRecord(canonical_json(record))


@pytest.mark.parametrize("key", ("deployment_id", "environment_id", "recovery_generation"))
@pytest.mark.parametrize("value", (None, True, 1, "", "x\x00y", "x" * 513))
def test_identity_is_exact_text(key, value):
    record = authority().record
    record["identity"][key] = value
    with pytest.raises(EnrollmentError):
        EnrollmentAuthorityRecord(canonical_json(record))


def test_unicode_boundary_duplicate_fields_and_noncanonical_bytes():
    value = authority().record
    value["enrollment_id"] = "😀" * 512
    assert EnrollmentAuthorityRecord(canonical_json(value)).record == value
    raw = authority().canonical_bytes
    for invalid in (
        raw + b" ",
        raw.replace(b"{", b'{"domain":"memory_db",', 1),
        b"[]",
        b"null",
        b"\xff",
        bytearray(raw),
    ):
        with pytest.raises(EnrollmentError):
            EnrollmentAuthorityRecord(invalid)


@pytest.mark.parametrize("owner", (None, {}, object(), authority(), "application_db"))
def test_detached_records_selectors_and_arbitrary_objects_cannot_supply_custody(owner):
    with pytest.raises(EnrollmentError, match="domain_enrollment_owner_unavailable"):
        _load(owner)


def custody_arguments(domain):
    return dict(
        domain=domain,
        environment_root=None,
        private_directory=None,
        runtime=None,
        witness=None,
        original_inputs=None,
        selection=None,
        review_inputs=None,
        verifier=None,
        cancel_event=Event(),
        expires_at=datetime.now(UTC) + timedelta(seconds=30),
    )


@pytest.mark.parametrize("domain", tuple(FILES))
def test_new_adapter_binds_fixed_domain_to_the_actual_lower_capture_signature(monkeypatch, domain):
    """Call-wiring proof stops before originals; it does not fake successful custody."""
    from ai_support.deployment_control import domain_enrollment as product

    signature = inspect.signature(product._capture_originals)
    calls = []

    class BeforeOriginalCapture(Exception):
        pass

    async def stopped(*args, **kwargs):
        calls.append(signature.bind(*args, **kwargs).arguments["domain"])
        raise BeforeOriginalCapture

    monkeypatch.setattr(product, "_capture_originals", stopped)

    async def run():
        async with product.original_domain_enrollment(**custody_arguments(domain)):
            pytest.fail("Stopped original capture cannot yield custody")

    with pytest.raises(BeforeOriginalCapture):
        asyncio.run(run())
    assert calls == [domain]


@pytest.mark.parametrize("domain", (None, True, [], "application", "other_db"))
def test_invalid_domain_cannot_reach_original_capture(monkeypatch, domain):
    from ai_support.deployment_control import domain_enrollment as product

    async def forbidden(*args, **kwargs):
        pytest.fail("Invalid selector reached original capture")

    monkeypatch.setattr(product, "_capture_originals", forbidden)

    async def run():
        async with product.original_domain_enrollment(**custody_arguments(domain)):
            pytest.fail("Invalid domain yielded custody")

    with pytest.raises(EnrollmentError):
        asyncio.run(run())


@pytest.mark.parametrize("field", ("connection", "role", "inventory", "forward_authorized"))
def test_public_owner_has_no_caller_connection_inventory_or_authority_override(field):
    from ai_support.deployment_control.domain_enrollment import original_domain_enrollment

    with pytest.raises(TypeError):
        original_domain_enrollment(**(custody_arguments("application_db") | {field: object()}))
