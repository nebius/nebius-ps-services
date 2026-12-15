"""Physical attribution and savepoint lifecycle mechanics; no original-auth proof."""

import pickle
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from ai_support.contracts import canonical_json
from ai_support.deployment_control import c10_source_delta as product
from ai_support.deployment_control.c10_source_footprint import _CurrentSourceFootprint
from ai_support.domain_budgets import c10_tail_storage as storage
from ai_support.domain_budgets.enrollment_records import digest


def capture(tables):
    rows = tuple((name, tuple(values)) for name, values in tables.items())
    return _CurrentSourceFootprint(
        digest(
            canonical_json(
                [
                    (name, [(key.decode(), sha, size) for key, sha, size in values])
                    for name, values in rows
                ]
            )
        ),
        tuple((name, len(values)) for name, values in rows),
        sum(size for _, values in rows for _, _, size in values),
        rows,
    )


def row(key, content, size):
    return canonical_json(key), digest(content.encode()), size


def test_distinct_equal_content_rows_are_separate_and_shrink_never_offsets_growth():
    name = "aep.project_model_operations"
    before = capture({name: [row("shrink", "large", 100), row("grow", "small", 10)]})
    after = capture(
        {name: [row("shrink", "small", 10), row("grow", "large", 100), row("new", "large", 100)]}
    )
    changes = product._physical_changes(before, after)
    assert sum(item.growth[0] for item in changes) == 1
    assert sum(item.growth[1] for item in changes) == 190
    assert after.source_bytes - before.source_bytes == 100
    witnesses = product._source_witnesses(changes)
    assert len(witnesses) == 3
    assert witnesses == sorted(witnesses, key=lambda item: (item["relation"], item["key_sha256"]))


def test_same_key_in_distinct_relations_counts_twice_and_exact_replay_is_zero():
    before = capture(
        {"aep.project_model_disablement_audit": [], "aep.project_model_disablement_outbox": []}
    )
    after = capture({name: [row("operation", "same", 30)] for name, _ in before.rows})
    changes = product._physical_changes(before, after)
    assert [item.growth for item in changes] == [(1, 30), (1, 30)]
    assert len(product._source_witnesses(changes)) == 2
    assert product._physical_changes(after, after) == ()


@pytest.mark.parametrize("count", [5, 6])
def test_witness_limit_applies_to_actual_changed_rows(count):
    name = "aep.project_model_operations"
    changes = product._physical_changes(
        capture({name: []}), capture({name: [row(str(i), str(i), 1) for i in range(count)]})
    )
    if count == 5:
        assert len(product._source_witnesses(changes)) == 5
    else:
        with pytest.raises(ValueError):
            product._source_witnesses(changes)


@pytest.mark.parametrize("replacement", [[], [row("other", "same", 30)]])
def test_deletion_refuses_even_when_new_row_offsets_it(replacement):
    name = "aep.project_model_operations"
    with pytest.raises(ValueError, match="deletion"):
        product._physical_changes(
            capture({name: [row("old", "same", 30)]}), capture({name: replacement})
        )


def test_foreign_relation_is_not_an_ordinary_source_witness():
    name = "aep.project_model_qualifications"
    changes = product._physical_changes(
        capture({name: []}), capture({name: [row("q", "content", 10)]})
    )
    with pytest.raises(ValueError, match="foreign_row"):
        product._source_witnesses(changes)


def mechanics(monkeypatch):
    state = {"source": [], "metadata": [], "valid": True, "events": []}

    @contextmanager
    def transaction():
        previous = {key: list(state[key]) for key in ("source", "metadata")}
        state["events"].append("begin")
        try:
            yield
        except BaseException:
            state.update(previous)
            state["events"].append("rollback")
            raise
        else:
            state["events"].append("commit")

    owner = SimpleNamespace(_opened_connection=SimpleNamespace(transaction=transaction))
    lease = object()
    authority = SimpleNamespace(recheck=lambda: None)

    def check(actual, current):
        if actual is not owner or current is not lease or not state["valid"]:
            raise ValueError("actual custody lost")

    monkeypatch.setattr(product, "_assert_current", check)
    monkeypatch.setattr(product, "_capture_current", lambda *_: tuple(state["source"]))
    monkeypatch.setattr(storage, "_authority", lambda *_: authority)
    monkeypatch.setattr(
        storage, "_read", lambda *_: SimpleNamespace(head=None, metadata=tuple(state["metadata"]))
    )
    return owner, lease, state


@pytest.mark.parametrize("failure", ["missing", "cancel", "lock", "owner", "after_persist", "body"])
def test_entire_source_and_metadata_savepoint_rolls_back(monkeypatch, failure):
    owner, lease, state = mechanics(monkeypatch)
    with (
        pytest.raises((ValueError, RuntimeError)),
        product._source_change_current(owner, lease) as change,
    ):
        state["source"].append("source write")
        state["metadata"].append("metadata write")
        if failure != "missing":
            change.after = tuple(state["source"])
            change.persisted = SimpleNamespace(head=None, metadata=tuple(state["metadata"]))
        if failure in ("cancel", "lock"):
            state["valid"] = False
        elif failure == "owner":
            owner._current_source_change = object()
        elif failure == "after_persist":
            state["source"].append("unaccounted write")
        elif failure == "body":
            raise RuntimeError("source write failed")
    assert state["source"] == state["metadata"] == []
    assert state["events"] == ["begin", "rollback"]
    assert owner._current_source_change is None


def test_participant_cannot_serialize_nest_or_escape_its_context(monkeypatch):
    owner, lease, state = mechanics(monkeypatch)
    with product._source_change_current(owner, lease) as change:
        with pytest.raises(TypeError, match="cannot be serialized"):
            pickle.dumps(change)
        with (
            pytest.raises(ValueError, match="nested"),
            product._source_change_current(owner, lease),
        ):
            pytest.fail("nested participant entered")
        change.after = ()
        change.persisted = SimpleNamespace(head=None, metadata=())
    assert state["events"] == ["begin", "commit"]
    with pytest.raises(ValueError, match="unavailable"):
        product._assert_change(owner, lease, change)


def test_detached_owner_never_reaches_source_capture():
    with (
        pytest.raises(ValueError, match="owner_unavailable"),
        product._source_change_current(SimpleNamespace(), object()),
    ):
        pytest.fail("detached owner admitted")


def physical(relation, values, before, after):
    key = canonical_json([dict(sql_type="text", is_null=False, value=value) for value in values])
    return product._PhysicalChange(relation, key, before, after)


def test_actual_rows_have_exclusive_c10_categories_without_double_charge(monkeypatch):
    from tests.unit.test_c10_tail_records import identity, qualification

    ident = identity()
    q = qualification(ident)
    scope = (ident["deployment_id"], ident["environment_id"], ident["verification_id"])
    changes = [
        physical("configuration_verification_grants", scope, ("a" * 64, 100), ("b" * 64, 120)),
        physical("configuration_verification_completions", scope, None, ("c" * 64, 300)),
        physical(
            "configuration_verification_budgets",
            (ident["deployment_id"], ident["root_ledger_id"]),
            ("d" * 64, 30),
            ("e" * 64, 33),
        ),
        physical(
            "project_model_operations",
            (q["tenant_id"], q["application_project_id"], ident["operation_id"]),
            ("f" * 64, 40),
            ("1" * 64, 50),
        ),
        physical(
            "project_model_qualifications",
            (q["tenant_id"], q["application_project_id"], "q"),
            None,
            ("2" * 64, 400),
        ),
    ]
    owner = SimpleNamespace(
        _opened_connection=SimpleNamespace(
            execute=lambda *_: SimpleNamespace(fetchone=lambda: ("q",))
        )
    )
    monkeypatch.setattr(product, "_assert_current", lambda *_: None)
    request = dict(identity=ident, qualification_binding=q, transition="complete")
    actual = product._c10_growth(owner, None, request, changes)
    assert actual == dict(
        ordinary_rows=0,
        ordinary_bytes=0,
        completion_rows=1,
        completion_bytes=320,
        additional_rows=0,
        additional_bytes=3,
        qualification_rows=1,
        qualification_bytes=400,
        operation_bytes=10,
    )
    assert sum(value for name, value in actual.items() if name.endswith("bytes")) == sum(
        change.growth[1] for change in changes
    )
    for index in range(len(changes)):
        foreign = list(changes)
        original = foreign[index]
        foreign[index] = physical(original.relation, ("foreign",), original.before, original.after)
        with pytest.raises(ValueError, match="foreign_row"):
            product._c10_growth(owner, None, request, foreign)


@pytest.mark.parametrize("action", ["bind", "hold", "claim", "unknown", "revoke"])
def test_qualification_can_only_be_consumed_by_matching_completion(monkeypatch, action):
    from tests.unit.test_c10_tail_records import identity, qualification

    ident = identity()
    q = qualification(ident)
    row = physical(
        "project_model_qualifications",
        (q["tenant_id"], q["application_project_id"], "q"),
        None,
        ("2" * 64, 400),
    )
    owner = SimpleNamespace(
        _opened_connection=SimpleNamespace(
            execute=lambda *_: SimpleNamespace(fetchone=lambda: ("q",))
        )
    )
    monkeypatch.setattr(product, "_assert_current", lambda *_: None)
    with pytest.raises(ValueError, match="qualification_originals"):
        product._c10_growth(
            owner, None, dict(identity=ident, qualification_binding=q, transition=action), [row]
        )
