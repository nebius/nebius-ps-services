"""Offline bounded inventory controls; simulated SQL never proves installed custody."""

import copy
import hashlib
import json
from contextlib import contextmanager
from dataclasses import FrozenInstanceError

import pytest
from tests.fixtures.configuration_accounting import history

from ai_support.contracts import canonical_json
from ai_support.deployment_control import budget_allocation_inventory as product
from ai_support.deployment_control.budget_allocation_authority import BudgetAllocationError


def observation():
    return {
        "schema_version": 1,
        "coverage": "application_only",
        "deployment_id": "deployment",
        "environment_id": "environment",
        "recovery_generation": "recovery",
        "database_origin_sha256": "a" * 64,
        "binding_sha256": "b" * 64,
        "schema_origin_sha256": "c" * 64,
        "catalog_sha256": "d" * 64,
        "source_sha256": "e" * 64,
        "observed_at": "2026-12-12T01:02:03.123456Z",
        "row_counts": dict.fromkeys(product._NAMES, 0),
        "source_bytes": 0,
        "inventory_bytes": 0,
        "closure_reserved_bytes": 0,
        "closure_reserved_rows": 0,
        "verification_maxima": [],
        "unsupported_owners": [],
        "complete_allocation_accounting": False,
        "qualified_for_runtime": False,
    }


def test_detached_inventory_is_frozen_closed_and_always_incomplete():
    result = product.BudgetAllocationInventory(canonical_json(observation()))
    assert not result.complete_allocation_accounting and not result.qualified_for_runtime
    assert result.digest == hashlib.sha256(result.canonical_bytes).hexdigest()
    value = result.record
    value["row_counts"].clear()
    assert len(result.record["row_counts"]) == 23
    with pytest.raises(FrozenInstanceError):
        result.canonical_bytes = b"{}"
    assert result.canonical_bytes.decode() not in repr(result) and not hasattr(result, "__dict__")


@pytest.mark.parametrize("field", tuple(observation()))
@pytest.mark.parametrize("kind", ("missing", "null", "wrong"))
def test_every_inventory_field_is_required_nonnull_and_typed(field, kind):
    value = observation()
    if kind == "missing":
        del value[field]
    else:
        value[field] = None if kind == "null" else ["wrong"]
    with pytest.raises(BudgetAllocationError):
        product.BudgetAllocationInventory(canonical_json(value))


@pytest.mark.parametrize(
    "name",
    (
        "source_bytes",
        "inventory_bytes",
        "closure_reserved_bytes",
        "closure_reserved_rows",
        "schema_version",
    ),
)
@pytest.mark.parametrize("bad", (True, False, -1, 1.5, "1", 2**53))
def test_inventory_integer_fields_do_not_coerce(name, bad):
    value = observation()
    value[name] = bad
    with pytest.raises(BudgetAllocationError):
        product.BudgetAllocationInventory(
            json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
        )


def test_exact_limits_and_count_completeness():
    value = observation()
    value.update(
        source_bytes=64 * 1024**2, inventory_bytes=64 * 1024**2, closure_reserved_bytes=2**53 - 1
    )
    value["row_counts"][product._NAMES[0]] = 4096
    assert product.BudgetAllocationInventory(canonical_json(value)).record == value
    for name in ("source_bytes", "inventory_bytes"):
        bad = copy.deepcopy(value)
        bad[name] += 1
        with pytest.raises(BudgetAllocationError):
            product.BudgetAllocationInventory(canonical_json(bad))
    for key in product._NAMES:
        for mutation in ("omit", "overflow", "boolean"):
            bad = copy.deepcopy(value)
            if mutation == "omit":
                del bad["row_counts"][key]
            else:
                bad["row_counts"][key] = 4097 if mutation == "overflow" else True
            with pytest.raises(BudgetAllocationError):
                product.BudgetAllocationInventory(canonical_json(bad))
    value["row_counts"][product._NAMES[1]] = 1
    with pytest.raises(BudgetAllocationError):
        product.BudgetAllocationInventory(canonical_json(value))


def test_maxima_and_unsupported_closed_ordered_invariants():
    value = observation()
    ledger = {
        "root_ledger_id": "root",
        "tenant_id": "tenant",
        "policy_id": "policy",
        "policy_revision": 1,
        "policy_sha256": "f" * 64,
        "window_id": "window",
        "caps": dict.fromkeys(product._DIMENSIONS, 10),
        "charged_maxima": dict.fromkeys(product._DIMENSIONS, 1),
        "grant_count": 1,
        "unfinished_grant_count": 1,
    }
    value.update(verification_maxima=[ledger], closure_reserved_rows=1)
    assert product.BudgetAllocationInventory(canonical_json(value)).record == value
    for field in ledger:
        for action in ("missing", "null", "boolean"):
            bad = copy.deepcopy(value)
            if action == "missing":
                del bad["verification_maxima"][0][field]
            else:
                bad["verification_maxima"][0][field] = None if action == "null" else True
            with pytest.raises(BudgetAllocationError):
                product.BudgetAllocationInventory(canonical_json(bad))
    for owners in (
        ["unknown"],
        ["domain_budget_claim"] * 2,
        ["tenant_policy_claim", "domain_budget_claim"],
        [None],
        [True],
    ):
        with pytest.raises(BudgetAllocationError):
            product.BudgetAllocationInventory(
                canonical_json({**value, "unsupported_owners": owners})
            )
    for key, invalid in (
        ("grant_count", 0),
        ("unfinished_grant_count", 2),
        ("caps", {"tokens": 1}),
        ("charged_maxima", dict.fromkeys(product._DIMENSIONS, 11)),
    ):
        bad = copy.deepcopy(value)
        bad["verification_maxima"][0][key] = invalid
        with pytest.raises(BudgetAllocationError):
            product.BudgetAllocationInventory(canonical_json(bad))
    for ledgers in ([ledger, ledger], [ledger, {**ledger, "root_ledger_id": "earlier"}]):
        with pytest.raises(BudgetAllocationError):
            product.BudgetAllocationInventory(
                canonical_json({**value, "verification_maxima": ledgers})
            )


def test_typed_null_jsonnull_and_empty_content_have_independent_golden_preimages():
    column = product._Column("record", "jsonb", True)
    sqlnull = product._cell(column, True, 0, None)
    jsonnull = product._cell(column, False, 4, hashlib.sha256(b"null").hexdigest())
    assert canonical_json(sqlnull) == b'{"is_null":true,"sql_type":"jsonb","value":null}'
    expected = b'{"is_null":false,"sql_type":"jsonb","value":{"sha256":"74234e98afe7498fb5daf1f36ac2d78acc339464f950703b8c019892f982b90b","utf8_octets":4}}'
    assert canonical_json(jsonnull) == expected
    assert (
        hashlib.sha256(expected).hexdigest() != hashlib.sha256(canonical_json(sqlnull)).hexdigest()
    )
    bytea = product._cell(
        product._Column("record", "bytea", True), False, 0, hashlib.sha256(b"").hexdigest()
    )
    text = product._cell(product._Column("name", "text", True), False, 0, "")
    array = product._cell(
        product._Column("path", "text[]", True), False, 2, hashlib.sha256(b"[]").hexdigest()
    )
    assert len({canonical_json(cell) for cell in (sqlnull, jsonnull, bytea, text, array)}) == 5


def test_exact_jsonb_decimal_bytes_never_round_through_binary64():
    first, second = b"0.10000000000000000001", b"0.10000000000000000002"
    assert float(first) == float(second)
    column = product._Column("record", "jsonb", False)
    a, b = [
        product._cell(column, False, len(raw), hashlib.sha256(raw).hexdigest())
        for raw in (first, second)
    ]
    assert canonical_json(a) != canonical_json(b)
    assert "::text" in product._expression(column)


@pytest.mark.parametrize(
    "kind,isnull,size,value",
    (
        ("text", False, 1, "é"),
        ("text", False, 1, "\x00"),
        ("bigint", False, 2, "01"),
        ("bigint", False, 2, "-0"),
        ("bigint", False, 20, "9223372036854775808"),
        ("bigint", False, 1, True),
        ("boolean", False, 4, 1),
        ("boolean", False, 4, False),
        ("timestamptz", False, 27, "2026-02-30T00:00:00.000000Z"),
        ("timestamptz", False, 27, "infinity"),
        ("bytea", False, 2, "A" * 64),
        ("jsonb", True, 4, None),
        ("jsonb", 0, 0, None),
        ("text", True, 0, None),
    ),
)
def test_cells_refuse_malformed_types_bounds_and_nonnullable_null(kind, isnull, size, value):
    with pytest.raises((BudgetAllocationError, UnicodeError)):
        product._cell(product._Column("test", kind, False), isnull, size, value)


def triples(table, suffix="a"):
    values = []
    for column in table.columns:
        if column.nullable:
            triple = (True, 0, None)
        elif column.sql_type == "text":
            value = suffix + "-" + column.name
            triple = (False, len(value.encode("utf-8")), value)
        elif column.sql_type == "bigint":
            triple = (False, 1, "0")
        elif column.sql_type == "boolean":
            triple = (False, 5, False)
        elif column.sql_type == "timestamptz":
            triple = (False, 27, "2026-01-01T00:00:00.000000Z")
        else:
            triple = (False, 2, hashlib.sha256(b"{}").hexdigest())
        values.extend(triple)
    return tuple(values)


class Scan:
    def __init__(self, table, rows, *, total=None, count=None, bounded=True):
        self.table, self.rows = table, rows
        self.total = sum(sum(row[1::3]) for row in rows) if total is None else total
        self.count = len(rows) if count is None else count
        self.bounded, self.closed, self.fetched, self.queries = bounded, False, 0, []

    def execute(self, statement, parameters=None):
        self.queries.append((statement, parameters))
        return self

    def fetchone(self):
        return self.count, self.total, self.bounded

    @contextmanager
    def cursor(self, *, name, row_factory):
        assert name == "allocation_inventory_rows" and row_factory is product.tuple_row
        try:
            yield self
        finally:
            self.closed = True

    def __iter__(self):
        for row in self.rows:
            self.fetched += 1
            yield row


def scan(connection, **kwargs):
    return product._scan(
        connection,
        connection.table,
        remaining_rows=4096,
        remaining_bytes=64 * 1024**2,
        check=lambda: None,
        **kwargs,
    )


@pytest.mark.parametrize("table", product._TABLES, ids=lambda t: t.name)
def test_each_fixed_relation_nonempty_fingerprint_and_every_cell_mutation(table):
    values = triples(table)
    first, content, _ = product._row(table, values)
    assert content == sum(values[1::3])
    for index, column in enumerate(table.columns):
        changed = list(values)
        start = index * 3
        if column.nullable:
            if column.sql_type == "text":
                changed[start : start + 3] = (False, 1, "x")
            elif column.sql_type == "bigint":
                changed[start : start + 3] = (False, 1, "1")
            elif column.sql_type == "timestamptz":
                changed[start : start + 3] = (False, 27, "2026-01-01T00:00:00.000000Z")
            else:
                changed[start : start + 3] = (False, 1, "1" * 64)
        elif column.sql_type == "text":
            changed[start + 2] += "x"
            changed[start + 1] += 1
        elif column.sql_type == "bigint":
            changed[start + 2] = "1"
        elif column.sql_type == "boolean":
            changed[start + 1 : start + 3] = (4, True)
        elif column.sql_type == "timestamptz":
            changed[start + 2] = "2026-01-01T00:00:01.000000Z"
        else:
            changed[start + 2] = "f" * 64
        assert product._row(table, tuple(changed))[0]["row_sha256"] != first["row_sha256"]
        changed[start + 1] = True
        with pytest.raises(BudgetAllocationError):
            product._row(table, tuple(changed))
    connection = Scan(table, [values])
    rows, length, _ = scan(connection)
    assert rows == {"name": table.name, "rows": [first]} and length == content and connection.closed
    assert "count(*)" in connection.queries[0][0] and "WHERE" not in connection.queries[1][0]


@pytest.mark.parametrize("table", product._TABLES, ids=lambda t: t.name)
def test_each_table_has_pre_materialization_oversize_overflow_and_malformed_controls(table):
    for kwargs in (
        {"count": 4097},
        {"total": 64 * 1024**2 + 1},
        {"bounded": False},
        {"total": -1},
        {"count": True},
    ):
        connection = Scan(table, [triples(table)], **kwargs)
        with pytest.raises(BudgetAllocationError):
            scan(connection)
        assert connection.fetched == 0
    connection = Scan(table, [triples(table)[:-1]])
    with pytest.raises(BudgetAllocationError):
        scan(connection)
    assert connection.closed


def test_row_sorting_is_unsigned_canonical_bytes_and_duplicate_keys_refuse():
    table = next(t for t in product._TABLES if t.name == "aep.budget_operations")
    a, b = triples(table, "é"), triples(table, "a")
    assert scan(Scan(table, [a, b]))[:2] == scan(Scan(table, [b, a]))[:2]
    with pytest.raises(BudgetAllocationError, match="incomplete"):
        scan(Scan(table, [a, a]))
    connection = Scan(table, [a])
    with pytest.raises(InterruptedError):
        product._scan(
            connection,
            table,
            remaining_rows=4096,
            remaining_bytes=64 * 1024**2,
            check=lambda: (_ for _ in ()).throw(InterruptedError()),
        )
    assert connection.closed


def test_row_has_independently_constructed_rfc8785_preimage():
    table = next(t for t in product._TABLES if t.name == "aep.budget_operations")
    values = tuple(v for text in ("t", "p", "o", "r") for v in (False, 1, text))
    row, size, _ = product._row(table, values)
    cells = [
        b'{"is_null":false,"sql_type":"text","value":"' + text + b'"}'
        for text in (b"t", b"p", b"o", b"r")
    ]
    expected = (
        b'{"cells":['
        + b",".join(b'"' + hashlib.sha256(c).hexdigest().encode() + b'"' for c in cells)
        + b'],"format":"aep.budget-allocation-inventory-row.v1","key":['
        + b",".join(cells[:3])
        + b'],"table":"aep.budget_operations"}'
    )
    assert size == 4 and row["row_sha256"] == hashlib.sha256(expected).hexdigest()


@pytest.mark.parametrize("state", ("issued", "held", "claimed", "unknown", "completed"))
@pytest.mark.parametrize("revoked", (True, False))
def test_reserves_include_full_future_artifacts_text_and_completed_revocation(state, revoked):
    (row,) = history((state,), revoked=revoked)
    actual_source, actual_inventory = product._reserves(row)
    if state == "completed":
        assert actual_source == 0
        assert actual_inventory == (
            0 if revoked else 27 + 16 - len(str(row["reservation_revision"]))
        )
        return
    # Independent content accounting, deliberately including non-BLOB additions.
    missing_claim = 1048576 if state in ("issued", "held") else 0
    missing_request = 64 + len(row["operation_id"].encode()) if state == "issued" else 0
    missing_attempt = 128 if state in ("issued", "held") else 0
    common = missing_claim + missing_request + missing_attempt + 9 - len(state)
    reservation = len(row["reservation_id"].encode())
    expected_source = common + 1048576 + 2097152 + reservation + 192
    expected_inventory = (
        common
        + 16
        - len(str(row["reservation_revision"]))
        + 16
        + (0 if revoked else 27)
        + len("deployment")
        + len(row["environment"])
        + len(row["verification_id"])
        + reservation
        + 1048576
        + 2097152
        + 8388608
        + 192
    )
    assert (actual_source, actual_inventory) == (expected_source, expected_inventory)
    assert actual_inventory > actual_source and actual_source > 3 * 1048576


class Accounting:
    def __init__(self, rows):
        self.rows, self.closed, self.names = rows, [], []

    @contextmanager
    def cursor(self, *, name, row_factory):
        self.names.append(name)
        try:
            yield self
        finally:
            self.closed.append(name)

    def execute(self, query, parameters):
        if query.startswith("SELECT record,record_sha256,original_inputs"):
            r = next(
                row
                for row in self.rows
                if row["environment"] == parameters[1] and row["generation"] == parameters[2]
            )
            self.imported = (
                r["import_record"],
                r["import_sha256"],
                r["original"],
                r["original_sha256"],
            )
            return self
        assert parameters == ("deployment", 1025)

    def fetchone(self):
        return self.imported

    def __iter__(self):
        return iter(self.rows)


def test_real_original_accounting_validation_is_reused_for_all_states():
    rows = history(
        ("issued", "held", "claimed", "unknown", "completed"),
        environments=["e" + str(i) for i in range(5)],
    )
    connection = Accounting(rows)
    source, reserve, maxima, seen = product._accounting(connection, "deployment", lambda: None)
    assert source == sum(row["source_bytes"] for row in rows)
    assert reserve == sum(product._reserves(row)[1] for row in rows)
    assert maxima[0]["grant_count"] == 5 and maxima[0]["unfinished_grant_count"] == 4
    assert len(seen) == 5 and connection.names == connection.closed
    for field in ("grant_sha256", "original_sha256", "import_sha256"):
        broken = copy.deepcopy(rows)
        broken[0][field] = "f" * 64
        with pytest.raises(ValueError):
            product._accounting(Accounting(broken), "deployment", lambda: None)


def test_original_repeated_source_occurrences_cannot_be_deduplicated():
    rows = history(("issued", "issued", "issued"))
    for row in rows:
        row["source_bytes"] = 32 * 1024**2
    with pytest.raises(ValueError):
        product._accounting(Accounting(rows), "deployment", lambda: None)


def test_unsupported_ownership_and_orphan_grants_are_never_adopted():
    metadata = {name: [] for name in product._NAMES}
    assert product._classification(metadata, "deployment", set()) == []
    for name in product._NAMES:
        if (
            name.startswith("aep.budget_")
            or name == "aep.tenant_budget_policies"
            or name.startswith("aep.resource_")
            and name != "aep.resource_pools"
        ):
            value = copy.deepcopy(metadata)
            value[name] = [{}]
            assert product._classification(value, "deployment", set())
    metadata["aep.resource_pools"] = [
        {
            "total_limit": "10",
            "normal_limit": "8",
            "control_reserve": "2",
            "partitioned": "0",
            "charged": "0",
        }
    ]
    assert product._classification(metadata, "deployment", set()) == []
    metadata["aep.resource_pools"][0]["partitioned"] = "1"
    assert product._classification(metadata, "deployment", set()) == ["physical_allocation_claim"]
    metadata["aep.configuration_verification_grants"] = [
        {"deployment_id": "deployment", "environment_id": "e", "verification_id": "v"}
    ]
    with pytest.raises(BudgetAllocationError):
        product._classification(metadata, "deployment", set())
    assert "unlinked_verification_history" in product._classification(
        metadata, "deployment", {("e", "v")}
    )
    metadata["aep.configuration_publication_heads"] = [{"deployment_id": "foreign"}]
    assert "foreign_configuration_scope" in product._classification(
        metadata, "deployment", {("e", "v")}
    )


def test_empty_imports_are_not_permission_and_external_callbacks_are_rejected():
    from tests.unit.test_budget_allocation_authority import purpose

    with pytest.raises(BudgetAllocationError, match="original_unavailable"):
        product._join_imports(None, [], purpose(), lambda: None)
    with pytest.raises(BudgetAllocationError, match="owner_unavailable"):
        product._capture(None, original=object(), authority=object(), check=lambda: None)


def catalog_payload():
    return {
        "binding": {"owner_role": "fixture_owner", "migration_role": "fixture_migration"},
        "schema": {"origin": {"operation_id": "schema"}},
    }


class Catalog:
    def __init__(self, mutate=None):
        self.mutate = mutate
        self.calls = []

    def execute(self, statement, parameters):
        self.calls.append(statement)
        table = next(table for table in product._TABLES if table.name == parameters[0])
        rls = table.global_visibility == "allocation_inventory_original"
        if "FROM pg_class" in statement:
            self.answer = ("r", "p", rls, rls, False, "fixture_owner")
            kind = "relation"
        elif "FROM pg_attribute" in statement:
            self.answer = [
                (c.name, product._PG_TYPES[c.sql_type], c.nullable) for c in table.columns
            ]
            kind = "columns"
        elif "FROM pg_constraint" in statement:
            self.answer = [(list(table.primary_key),)]
            kind = "key"
        else:
            assert "FROM pg_policy" in statement
            self.answer = (
                [("r", True, ["fixture_owner"], "(SESSION_USER = 'fixture_migration'::name)", None)]
                if rls
                else []
            )
            kind = "policy"
        if self.mutate:
            self.answer = self.mutate(kind, table, self.answer)
        return self

    def fetchone(self):
        return self.answer

    def fetchall(self):
        return self.answer


def test_catalog_constants_match_independent_approved_descriptor_digest():
    # All descriptor content is ASCII; this independent stdlib encoding is the RFC8785 byte sequence.
    encoded = json.dumps(product._descriptors(), sort_keys=True, separators=(",", ":")).encode()
    assert (
        hashlib.sha256(encoded).hexdigest()
        == "570a4a084a5c1e568cfc48d94f083c097ca8b5e3e71066c7fa735d17b35fd4b0"
    )
    assert tuple(sorted(product._NAMES)) == product._NAMES and len(set(product._NAMES)) == 23
    connection = Catalog()
    assert (
        product._verify_catalog(connection, catalog_payload(), lambda: None)
        == hashlib.sha256(canonical_json(product._catalog(catalog_payload()))).hexdigest()
    )
    assert len(connection.calls) == 4 * 23


@pytest.mark.parametrize("kind", ("relation", "columns", "key", "policy"))
@pytest.mark.parametrize("table_name", product._NAMES)
def test_each_table_catalog_tampering_refuses(kind, table_name):
    def mutate(actual, table, answer):
        if actual == kind and table.name == table_name:
            return None if kind == "relation" else [] if answer else [("unexpected",)]
        return answer

    with pytest.raises(BudgetAllocationError, match="original_unavailable"):
        product._verify_catalog(Catalog(mutate), catalog_payload(), lambda: None)


@pytest.mark.parametrize(
    "index,bad",
    (
        (0, "*"),
        (1, False),
        (2, ["public"]),
        (2, ["fixture_owner", "unrelated"]),
        (3, "true"),
        (3, "(CURRENT_USER = 'fixture_migration'::name)"),
        (3, "(SESSION_USER = 'other'::name)"),
        (4, "true"),
    ),
)
def test_policy_command_roles_predicate_permissiveness_and_with_check_are_exact(index, bad):
    def mutate(kind, table, answer):
        if kind == "policy" and answer:
            changed = list(answer[0])
            changed[index] = bad
            return [tuple(changed)]
        return answer

    with pytest.raises(BudgetAllocationError):
        product._verify_catalog(Catalog(mutate), catalog_payload(), lambda: None)


def test_source_fingerprint_independent_preimage_and_every_context_field():
    value = observation()
    identity = {
        name: value.pop(name) for name in ("deployment_id", "environment_id", "recovery_generation")
    }
    for name in ("schema_version", "observed_at", "source_sha256"):
        value.pop(name)
    tables = [{"name": name, "rows": []} for name in product._NAMES]
    before = product._source_hash(identity, tables, value)
    independent = {
        "format": "aep.budget-allocation-inventory-source.v1",
        "identity": identity,
        "tables": tables,
        **value,
    }
    assert (
        before
        == hashlib.sha256(
            json.dumps(independent, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
    )
    for name in value:
        changed = copy.deepcopy(value)
        if type(changed[name]) is bool:
            changed[name] = True
        elif type(changed[name]) is int:
            changed[name] += 1
        elif type(changed[name]) is str:
            changed[name] += "x"
        elif type(changed[name]) is dict:
            changed[name][product._NAMES[0]] += 1
        else:
            changed[name] = ["changed"]
        assert product._source_hash(identity, tables, changed) != before, name
    for name in identity:
        assert (
            product._source_hash({**identity, name: identity[name] + "x"}, tables, value) != before
        )
    # Clock is sampled separately and cannot enter this preimage interface.
    import inspect

    assert list(inspect.signature(product._source_hash).parameters) == [
        "identity",
        "tables",
        "values",
    ]


def declared_import():
    import base64
    from types import SimpleNamespace

    from tests.fixtures.global_budget import global_budget_policy
    from tests.unit.test_budget_allocation_authority import purpose
    from tests.unit.test_foundation_contract import budget_policy

    from ai_support.deployment_control.configuration_inputs import (
        LOADER_BYTES,
        LOADER_PUBLIC,
        PublicationLoaderInputs,
    )

    tenant = budget_policy()
    global_policy = global_budget_policy(tenant)
    raw_tenant, raw_global = canonical_json(tenant), canonical_json(global_policy)
    purpose_value = purpose()
    purpose_value.update(
        global_policy_sha256=product.digest(raw_global),
        authority_id=global_policy["authority_id"],
        window_id=global_policy["window_id"],
    )
    purpose_value["identity"]["deployment_id"] = tenant["deployment_id"]
    evidence = {
        "repository_binding_id": "repo\x00preserved",
        "environment_id": "environment",
        "commit_sha": "a" * 40,
        "configuration_digest": "b" * 64,
        "review_evidence_id": "review",
        "review_policy_digest": "f" * 64,
        "source": "direct_git",
        "review_status": "approved",
    }
    desired = {
        key: evidence[key]
        for key in (
            "repository_binding_id",
            "environment_id",
            "commit_sha",
            "configuration_digest",
            "review_evidence_id",
        )
    }
    desired["generation"] = 1
    profile = {
        "spec": {
            "project_execution": {
                "tenant_budget_policy_digest": product.digest(raw_tenant),
                "global_budget_policy_digest": product.digest(raw_global),
            }
        }
    }
    content = dict.fromkeys(LOADER_BYTES, b"{}")
    content.update(
        raw_tenant_budget_policy=raw_tenant,
        raw_global_budget_policy=raw_global,
        raw_payload=canonical_json(profile),
        raw_manifest=canonical_json({"artifacts": [{"digest": "a" * 64}]}),
    )
    profile["spec"].update(configuration_digest="b" * 64, release_manifest_digest="c" * 64)
    public = dict.fromkeys(LOADER_PUBLIC, {})
    public.update(
        expected_deployment_id=tenant["deployment_id"],
        expected_environment_id="environment",
        expected_repository_binding_id="repo\x00preserved",
    )
    loader = PublicationLoaderInputs(
        canonical_json(
            {
                "bytes": {key: base64.b64encode(value).decode() for key, value in content.items()},
                "public": public,
                "artifacts": {},
            }
        )
    )
    imported = SimpleNamespace(
        record={
            "deployment_id": tenant["deployment_id"],
            "environment_id": "environment",
            "desired_revision": desired,
            "review_evidence": evidence,
            "recovery_generation": "recovery",
            "release_manifest_digest": "c" * 64,
            "profile_sha256": product.digest(canonical_json(profile)),
            "policy_sha256": product.digest(raw_tenant),
        }
    )
    return imported, loader, purpose_value


def test_original_import_purpose_joins_real_budget_semantics_without_current_authority():
    imported, loader, purpose = declared_import()
    assert product._import_purpose(imported, loader, purpose) == canonical_json(
        ["environment", "repo\x00preserved", "f" * 64]
    )
    for name in ("global_policy_sha256", "authority_id", "window_id"):
        bad = copy.deepcopy(purpose)
        bad[name] = "wrong"
        with pytest.raises(ValueError):
            product._import_purpose(imported, loader, bad)
    for name in (
        "environment_id",
        "repository_binding_id",
        "configuration_digest",
        "commit_sha",
        "review_evidence_id",
        "source",
        "review_status",
    ):
        bad = copy.deepcopy(imported)
        bad.record["review_evidence"][name] = "wrong"
        with pytest.raises(ValueError):
            product._import_purpose(bad, loader, purpose)


@pytest.mark.parametrize("retained_environment", ("environment", "another-environment"))
def test_retained_import_environment_cannot_substitute_for_selected_scope(
    monkeypatch, retained_environment
):
    from ai_support.deployment_control import configuration_publication

    imported, loader, purpose = declared_import()
    imported.digest = hashlib.sha256(canonical_json(imported.record)).hexdigest()
    purpose["identity"]["environment_id"] = retained_environment
    purpose["review_sources"] = [
        {
            "source_environment_id": "environment",
            "repository_binding_id": "repo\x00preserved",
            "review_policy_digest": "f" * 64,
        }
    ]
    row = {
        "deployment_id": imported.record["deployment_id"],
        "environment_id": retained_environment,
        "generation": "1",
        "record_sha256": imported.digest,
        "original_inputs_sha256": hashlib.sha256(loader.transport_bytes).hexdigest(),
    }

    def load_retained(connection, deployment, environment, generation):
        assert (deployment, environment, generation) == (
            row["deployment_id"],
            row["environment_id"],
            1,
        )
        return imported, loader

    # The retained-row seam models SQL's independent key and canonical content.
    # Policy parsing and all purpose joins execute the real implementation.
    monkeypatch.setattr(configuration_publication, "_import", load_retained)
    if retained_environment == "environment":
        product._join_imports(None, [row], purpose, lambda: None)
    else:
        purpose["identity"]["recovery_generation"] = "other-recovery"
        with pytest.raises(BudgetAllocationError, match="original_unavailable"):
            product._join_imports(None, [row], purpose, lambda: None)


def test_valid_unpartitioned_pool_can_retain_unassigned_capacity():
    metadata = {name: [] for name in product._NAMES}
    metadata["aep.resource_pools"] = [
        {
            "total_limit": "10",
            "normal_limit": "7",
            "control_reserve": "2",
            "partitioned": "0",
            "charged": "0",
        }
    ]
    assert product._classification(metadata, "deployment", set()) == []
    metadata["aep.resource_pools"][0].update(partitioned="1", charged="2")
    with pytest.raises(BudgetAllocationError):
        product._classification(metadata, "deployment", set())


@pytest.mark.parametrize(
    "table",
    [t for t in product._TABLES if any(c.sql_type == "bigint" for c in t.columns)],
    ids=lambda t: t.name,
)
@pytest.mark.parametrize("value", ("-1", "9007199254740992"))
def test_raw_signed64_codec_does_not_admit_invalid_financial_counters(table, value):
    column = product._Column("counter", "bigint", False)
    assert product._cell(column, False, len(value), value)["value"] == value
    for index, column in enumerate(table.columns):
        if column.sql_type != "bigint":
            continue
        row = list(triples(table))
        row[index * 3 : index * 3 + 3] = (False, len(value), value)
        with pytest.raises(BudgetAllocationError):
            product._row(table, tuple(row))


@pytest.mark.parametrize("field", ("complete_allocation_accounting", "qualified_for_runtime"))
@pytest.mark.parametrize("value", (True, 0, 1, "false"))
def test_observation_cannot_carry_positive_or_coerced_authority(field, value):
    with pytest.raises(BudgetAllocationError):
        product.BudgetAllocationInventory(canonical_json({**observation(), field: value}))


def test_inventory_never_enables_the_original_unconditional_current_policy_gate():
    from ai_support.deployment_control.configuration_verification import _require_current_policy

    product.BudgetAllocationInventory(canonical_json(observation()))
    with pytest.raises(ValueError, match="^configuration_current_policy_unavailable$"):
        _require_current_policy()


def test_source_lock_sequence_checks_original_cancellation_before_every_lock():
    from types import SimpleNamespace

    calls, locks = [], []
    error = InterruptedError("declared original cancellation")

    def check():
        calls.append(1)
        if len(calls) == 2:
            raise error

    with pytest.raises(InterruptedError) as caught:
        product._lock_sources(SimpleNamespace(execute=locks.append), check)
    assert caught.value is error
    assert locks == [f"LOCK TABLE {product._NAMES[0]} IN SHARE MODE"]
