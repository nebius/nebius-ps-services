"""Pure purpose grammar and protected-file mechanics, not genuine custody proof."""

import asyncio
import copy
import pickle
from dataclasses import FrozenInstanceError
from types import SimpleNamespace

import pytest
from tests.unit.test_configuration_database import session as session

from ai_support.contracts import canonical_json
from ai_support.deployment_control import budget_allocation_authority as product
from ai_support.deployment_control.configuration_database import _ConfigurationDatabase
from ai_support.deployment_control.configuration_inputs import digest


def purpose():
    return {
        "format": "aep.installation-budget-allocation-authority.v1",
        "purpose": "configuration-verification-allocation-v1",
        "profile": "configuration-verification-only-v1",
        "operation_id": "allocation-1",
        "original_authority_sha256": "a" * 64,
        "database_origin_sha256": "b" * 64,
        "schema_origin_sha256": "c" * 64,
        "installation_operation_id": "00000000-0000-0000-0000-000000000000",
        "identity": {
            "deployment_id": "deployment",
            "environment_id": "environment",
            "recovery_generation": "recovery",
        },
        "binding_sha256": "d" * 64,
        "global_policy_sha256": "e" * 64,
        "authority_id": "authority",
        "window_id": "window",
        "window_start": "2026-01-01T00:00:00.000000Z",
        "window_end": "2027-01-01T00:00:00.000000Z",
        "review_sources": [
            {
                "source_environment_id": "environment",
                "repository_binding_id": "repo\x00preserved",
                "review_policy_digest": "f" * 64,
            }
        ],
    }


def test_exact_canonical_purpose_and_retained_repository_nul():
    value = purpose()
    raw = canonical_json(value)
    assert product._purpose(raw) == value
    assert b"repo\\u0000preserved" in raw
    value["authority_id"] = "é" * 512
    assert product._purpose(canonical_json(value))["authority_id"] == value["authority_id"]


@pytest.mark.parametrize("field", tuple(purpose()))
@pytest.mark.parametrize("kind", ("missing", "null", "wrong"))
def test_every_purpose_field_is_required_nonnull_and_typed(field, kind):
    value = purpose()
    if kind == "missing":
        del value[field]
    else:
        value[field] = None if kind == "null" else 1
    with pytest.raises(product.BudgetAllocationError):
        product._purpose(canonical_json(value))


@pytest.mark.parametrize(
    "field,value",
    (
        ("format", "other"),
        ("purpose", "other"),
        ("profile", "other"),
        ("operation_id", "x" * 129),
        ("operation_id", "é"),
        ("operation_id", "a/b"),
        ("original_authority_sha256", "A" * 64),
        ("binding_sha256", "d" * 63),
        ("installation_operation_id", "00000000-0000-0000-0000-00000000000A"),
        ("window_start", "2026-02-30T00:00:00.000000Z"),
        ("window_start", "2026-01-01T00:00:60.000000Z"),
        ("window_start", "2026-01-01T00:00:00Z"),
        ("window_start", "2026-01-01T00:00:00.000000+00:00"),
        ("window_start", "2027-01-01T00:00:00.000000Z"),
        ("window_end", "2025-01-01T00:00:00.000000Z"),
        ("authority_id", "a\x00b"),
        ("authority_id", ""),
        ("window_id", "w" * 513),
        ("review_sources", []),
        ("identity", {}),
        ("review_sources", [{}]),
    ),
)
def test_purpose_refuses_aliases_unsafe_bounds_and_invalid_calendar(field, value):
    record = purpose()
    record[field] = value
    with pytest.raises(product.BudgetAllocationError):
        product._purpose(canonical_json(record))


@pytest.mark.parametrize("nested", ("identity", "review_sources"))
def test_nested_shapes_are_closed_and_every_field_is_required(nested):
    good = purpose()
    target = good[nested] if nested == "identity" else good[nested][0]
    for key in target:
        for replacement in (None, True, 12, [], {}):
            value = copy.deepcopy(good)
            row = value[nested] if nested == "identity" else value[nested][0]
            row[key] = replacement
            with pytest.raises(product.BudgetAllocationError):
                product._purpose(canonical_json(value))
        value = copy.deepcopy(good)
        row = value[nested] if nested == "identity" else value[nested][0]
        del row[key]
        with pytest.raises(product.BudgetAllocationError):
            product._purpose(canonical_json(value))
    target["extra"] = "value"
    with pytest.raises(product.BudgetAllocationError):
        product._purpose(canonical_json(good))


def test_review_sources_are_byte_sorted_unique_and_bounded():
    value = purpose()
    value["review_sources"] = [
        {**value["review_sources"][0], "source_environment_id": f"environment-{i:03}"}
        for i in range(256)
    ]
    assert len(product._purpose(canonical_json(value))["review_sources"]) == 256
    for rows in (
        list(reversed(value["review_sources"])),
        [value["review_sources"][0]] * 2,
        value["review_sources"] + [value["review_sources"][-1]],
    ):
        with pytest.raises(product.BudgetAllocationError):
            product._purpose(canonical_json({**value, "review_sources": rows}))


def test_raw_parser_rejects_duplicate_noncanonical_and_resource_bounds():
    raw = canonical_json(purpose())
    for invalid in (
        b"",
        b"{}" * (product._MIB // 2 + 1),
        b" " + raw,
        raw[:-1] + b',"window_id":"window"}',
        b"\xff",
        b"[" * 34 + b"0" + b"]" * 34,
        b"[NaN]",
        bytearray(raw),
        raw.decode(),
    ):
        with pytest.raises(product.BudgetAllocationError):
            product._purpose(invalid)


class Hostile:
    def __getattribute__(self, name):
        raise AssertionError("hostile attribute callback")

    def __len__(self):
        raise AssertionError("hostile length callback")


def test_hostile_raw_and_owner_reject_without_callbacks():
    for value in (Hostile(), object(), None, True):
        with pytest.raises(product.BudgetAllocationError):
            product._purpose(value)
        with pytest.raises(product.BudgetAllocationError, match="owner_unavailable"):
            product._load(value)


def bound(tmp_path, monkeypatch):
    """Explicit simulated lineage for file-mechanics units only."""
    tmp_path.chmod(0o700)
    value = purpose()
    original = SimpleNamespace(
        raw=b"declared-original",
        value={"intent": {"operation_id": value["installation_operation_id"]}},
    )
    payload = {
        "origin": {"identity": value["identity"], "operation_id": "database-operation"},
        "schema": {"origin": {"operation_id": "schema-operation"}},
        "binding": {"database_name": "application_db"},
    }
    value.update(
        original_authority_sha256=digest(original.raw),
        database_origin_sha256=digest(canonical_json(payload["origin"])),
        schema_origin_sha256=digest(canonical_json(payload["schema"]["origin"])),
        binding_sha256=digest(canonical_json(payload["binding"])),
    )
    owner = object.__new__(_ConfigurationDatabase)
    owner._lineage = SimpleNamespace(
        originals=SimpleNamespace(root=tmp_path, journal=SimpleNamespace(installation=original)),
        payload_raw=canonical_json(payload),
    )
    monkeypatch.setattr(_ConfigurationDatabase, "_local", lambda self: None)
    monkeypatch.setattr(product, "validate_payload", lambda value: value)
    path = tmp_path / product._FILE
    path.write_bytes(canonical_json(value))
    path.chmod(0o600)
    return owner, path


def test_loader_binds_file_identity_original_bytes_and_is_immutable(tmp_path, monkeypatch):
    owner, path = bound(tmp_path, monkeypatch)
    authority = product._load(owner)
    authority.recheck()
    detached = authority.value
    detached["window_id"] = "altered"
    assert authority.value["window_id"] == "window"
    with pytest.raises(FrozenInstanceError):
        authority.raw = b"{}"
    with pytest.raises(TypeError):
        pickle.dumps(authority)
    replacement = tmp_path / "replacement"
    replacement.write_bytes(path.read_bytes())
    replacement.chmod(0o600)
    replacement.replace(path)
    with pytest.raises(product.BudgetAllocationError):
        authority.recheck()


@pytest.mark.parametrize("mutation", ("bytes", "mode", "link", "missing", "payload", "original"))
def test_recheck_refuses_changed_protected_source(tmp_path, monkeypatch, mutation):
    owner, path = bound(tmp_path, monkeypatch)
    authority = product._load(owner)
    if mutation == "bytes":
        path.write_bytes(b"{}")
    elif mutation == "mode":
        path.chmod(0o644)
    elif mutation == "link":
        (tmp_path / "linked").hardlink_to(path)
    elif mutation == "missing":
        path.unlink()
    elif mutation == "payload":
        owner._lineage.payload_raw += b" "
    else:
        owner._lineage.originals.journal.installation.raw += b" "
    with pytest.raises((ValueError, OSError)):
        authority.recheck()


def test_original_cancellation_and_cleanup_are_not_relabelled(tmp_path, monkeypatch):
    from ai_support.deployment_control.installation_database_custody import (
        InstallationDatabaseCleanupPending,
    )

    owner, _ = bound(tmp_path, monkeypatch)
    for error in (asyncio.CancelledError(), InstallationDatabaseCleanupPending(owner)):

        def stop(self, error=error):
            raise error

        monkeypatch.setattr(_ConfigurationDatabase, "_local", stop)
        with pytest.raises(type(error)) as caught:
            product._load(owner)
        assert caught.value is error


def test_owner_method_has_no_authority_path_or_callback_parameters():
    import inspect

    assert list(
        inspect.signature(_ConfigurationDatabase.observe_budget_allocation_inventory).parameters
    ) == ["self"]
    assert list(inspect.signature(product._load).parameters) == ["owner"]


def test_original_observer_retains_refresh_lock_order_and_cleans_marker(session, monkeypatch):
    from ai_support.deployment_control import budget_allocation_inventory as inventory

    owner, lineage, _, connection = session
    observed = []
    monkeypatch.setattr(
        connection,
        "execute",
        lambda query, args=None: connection.events.append((query, args)),
        raising=False,
    )
    authority = SimpleNamespace(recheck=lambda: observed.append("recheck"))
    monkeypatch.setattr(
        product,
        "_load",
        lambda current: authority if current is owner else pytest.fail("wrong owner"),
    )
    original_end, original_cancel = owner._end, owner._cancel

    def capture(actual, *, original, authority, check):
        assert actual is connection and original is owner
        assert owner._allocation_inventory_connection is connection
        assert check.__self__ is owner and check.__func__ is _ConfigurationDatabase._local
        assert owner._end == original_end and owner._cancel is original_cancel
        observed.append("capture")
        return "declared-result"

    monkeypatch.setattr(inventory, "_capture", capture)

    async def run():
        try:
            assert await owner.observe_budget_allocation_inventory() == "declared-result"
            assert owner._allocation_inventory_connection is None
            assert not owner._workers
        finally:
            assert await owner.close()

    asyncio.run(run())
    events = connection.events
    assert events[:5] == ["begin", "_bounds", "_owner", "lock_schema", "verify_schema"]
    assert events[5] == (
        "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
        ("aep.budget.allocation:deployment",),
    )
    assert events[6:29] == [(f"LOCK TABLE {name} IN SHARE MODE", None) for name in inventory._NAMES]
    assert events[29:] == ["lock_platform", "pair", "_require_unsealed", "commit"]
    assert observed == ["capture", "recheck"]


@pytest.mark.parametrize("failure", ("schema", "capture"))
def test_original_observer_rolls_back_and_releases_marker_on_failure(session, monkeypatch, failure):
    from ai_support.deployment_control import budget_allocation_inventory as inventory
    from ai_support.deployment_control import configuration_database as database

    owner, _, _, connection = session
    monkeypatch.setattr(connection, "execute", lambda *args: None, raising=False)
    monkeypatch.setattr(product, "_load", lambda _: SimpleNamespace(recheck=lambda: None))
    fault = product.BudgetAllocationError("budget_allocation_incomplete")

    def refuse(*args, **kwargs):
        raise fault

    if failure == "schema":
        monkeypatch.setattr(database, "verify_schema", refuse)
        monkeypatch.setattr(
            inventory,
            "_capture",
            lambda *args, **kwargs: pytest.fail("capture ran after schema refusal"),
        )
    else:
        monkeypatch.setattr(inventory, "_capture", refuse)

    async def run():
        try:
            with pytest.raises(product.BudgetAllocationError) as caught:
                await owner.observe_budget_allocation_inventory()
            assert caught.value is fault and owner._allocation_inventory_connection is None
        finally:
            assert await owner.close()

    asyncio.run(run())
    assert connection.events[-1] == "rollback"


def test_purpose_replacement_during_recheck_is_detected_before_return(tmp_path, monkeypatch):
    owner, path = bound(tmp_path, monkeypatch)
    authority = product._load(owner)
    actual_read = product.protected

    def replace_after_read(target, limit):
        raw = actual_read(target, limit)
        replacement = tmp_path / "during-read"
        replacement.write_bytes(raw)
        replacement.chmod(0o600)
        replacement.replace(target)
        return raw

    monkeypatch.setattr(product, "protected", replace_after_read)
    with pytest.raises(product.BudgetAllocationError):
        authority.recheck()
