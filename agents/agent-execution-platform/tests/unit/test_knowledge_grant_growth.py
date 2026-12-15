"""Exercise the generated arithmetic as a scalar expression, without a product database."""

import sqlite3
from contextlib import closing

import pytest

from ai_support.knowledge import grant_admission_sql as owner


@pytest.mark.parametrize("tier,rows,mib", [(0, 3584, 96), (1, 3840, 112), (2, 4096, 128)])
@pytest.mark.parametrize("row_step,byte_step", [(0, 0), (1, 0), (0, 1), (-1, 1), (1, -1), (-1, -1)])
@pytest.mark.parametrize("family", range(4))
def test_projected_growth(tier, rows, mib, row_step, byte_step, family):
    # Only the portable integer predicate. No PostgreSQL transaction or trigger claim.
    counts = [0] * 4
    counts[family] = rows + row_step - 1
    charge = 3125
    before = mib * 1024**2 - charge + byte_step
    guard = owner._growth_guard()
    assert guard in owner._storage_guard("runtime")
    statement = f"""WITH totals(admissions,decisions,deliveries,pages,charged_bytes,charge,tier)
        AS (VALUES (?,?,?,?,?,?,?)) SELECT {guard} FROM totals"""
    with closing(sqlite3.connect(":memory:")) as db:
        assert db.execute(statement, (*counts, before, charge, tier)).fetchone() == (
            int(row_step <= 0 and byte_step <= 0),
        )


def test_guard_and_recount_bind_the_same_physical_projection():
    retain = owner._storage_guard("runtime")
    assert retain.count("charge:=octet_length(convert_to(to_jsonb(NEW)::text,'UTF8'))") == 1
    assert "charged_bytes=charged_bytes+charge" in retain
    assert "WHERE tenant_id=NEW.tenant_id AND " + owner._growth_guard() in retain
    assert "IF NOT FOUND OR aep.knowledge_grant_totals() IS NOT TRUE" in retain
    totals = owner._accounting()
    assert "a+d+e+p>4096 OR b>134217728" in totals
    assert totals.count("octet_length(convert_to(to_jsonb(r)::text,'UTF8'))") == 4
    assert "(admissions,decisions,deliveries,pages,charged_bytes)=(a,d,e,p,b)" in totals
    assert "WHERE admission_id=NEW.admission_id)>20" in retain


def test_reserve_is_derived_from_the_original_not_a_child_claim():
    guard = owner._storage_guard("runtime")
    assert "tier integer:=0" in guard
    assert "IF NEW.purpose='apply' AND v->'command'->>'action'='deny' THEN tier:=1" in guard
    assert (
        "IF parent->>'purpose'='apply' AND parent->'command'->>'action'='deny' THEN tier:=1"
        in guard
    )
    assert "IF v->>'outcome' IN ('denied','unavailable') THEN tier:=1" in guard
    assert guard.count("THEN 2 ELSE 1 END") == 1
    assert "tier:=CASE WHEN (v->>'denial_sha256') ~ '^[0-9a-f]{64}$' THEN 2 ELSE 1 END" in guard
    assert "v->>'tier'" not in guard
    assert (
        guard.index("ELSIF TG_TABLE_NAME='knowledge_grant_authorization_delivery'")
        < guard.index("tier:=CASE")
        < guard.index("INTO STRICT parent")
    )
