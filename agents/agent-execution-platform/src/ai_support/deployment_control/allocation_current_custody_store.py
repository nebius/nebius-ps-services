"""Bounded application SQL mechanics; no connection or record grants custody."""

from psycopg import sql

from . import allocation_current_custody_records as records
from .allocation_current_custody_schema import COLUMNS, PREFIX, verify_schema
from .budget_allocation_current import _held


def lock_gate(connection, deployment):
    """Early gate lock after the existing allocation guard, never a late repair."""
    _held(connection, deployment)
    connection.execute(
        "SELECT deployment_id FROM aep.allocation_current_heads WHERE deployment_id=%s FOR UPDATE",
        (deployment,),
    ).fetchall()


def read_snapshot(connection, binding, deployment):
    _held(connection, deployment)
    verify_schema(connection, binding)
    result = {}
    for kind, limit in (("authorities", 1), ("heads", 1), ("records", 12)):
        names = tuple(name for name, _, _ in COLUMNS[kind])
        rows = connection.execute(
            sql.SQL("SELECT {} FROM {} WHERE deployment_id=%s LIMIT %s").format(
                sql.SQL(",").join(map(sql.Identifier, names)), sql.Identifier("aep", PREFIX + kind)
            ),
            (deployment, limit + 1),
        ).fetchmany(limit + 1)
        records.require(len(rows) <= limit)
        result[kind] = [dict(zip(names, row, strict=True)) for row in rows]
    if not result["authorities"]:
        records.require(not any(result.values()))
        return None
    records.require(len(result["heads"]) == 1)
    a, h = result["authorities"][0], result["heads"][0]
    records.require(records.digest(a["purpose"]) == a["purpose_sha256"])
    records.require(records.authority(a["purpose"])["identity"]["deployment_id"] == deployment)
    head = records.record(h["record"], "head")
    records.require(records.digest(h["record"]) == h["record_sha256"])
    records.require(all(h[key] == head[key] for key in ("authority_sha256", "state", "revision")))
    entries = {}
    for row in result["records"]:
        records.require(row["slot"] not in entries)
        records.require(records.digest(row["record"]) == row["record_sha256"])
        entries[row["slot"]] = row["record"]
    records.require("intent" in entries)
    return records.validate(
        records.CustodySnapshot(
            a["purpose"], entries.pop("intent"), h["record"], tuple(sorted(entries.items()))
        )
    )


def _insert(connection, kind, row):
    names = tuple(name for name, _, _ in COLUMNS[kind])
    records.require(set(row) == set(names))
    connection.execute(
        sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
            sql.Identifier("aep", PREFIX + kind),
            sql.SQL(",").join(map(sql.Identifier, names)),
            sql.SQL(",").join(sql.Placeholder() for _ in names),
        ),
        tuple(row[name] for name in names),
    )


def persist(connection, binding, before, after):
    """Controlled SQL transition, not a supported original-owner entrypoint."""
    records.validate(after)
    deployment = records.authority(after.authority)["identity"]["deployment_id"]
    _held(connection, deployment)
    lock_gate(connection, deployment)
    actual = read_snapshot(connection, binding, deployment)
    records.require(actual == before, "allocation_current_cas")
    if before is None:
        records.require(after == records.reserve(after.authority))
        _insert(
            connection,
            "authorities",
            dict(
                deployment_id=deployment,
                purpose=after.authority,
                purpose_sha256=records.digest(after.authority),
            ),
        )
        pending = {"intent": after.intent}
    else:
        records.validate(before)
        records.require(before.authority == after.authority and before.intent == after.intent)
        old, new = dict(before.entries), dict(after.entries)
        records.require(all(new.get(k) == v for k, v in old.items()))
        pending = {k: v for k, v in new.items() if k not in old}
        records.require(len(pending) <= 1)
        if pending:
            key, raw = next(iter(pending.items()))
            records.require(records.append(before, key, raw) == after)
        else:
            records.require(before == after)
    for slot, raw in pending.items():
        _insert(
            connection,
            "records",
            dict(
                deployment_id=deployment, slot=slot, record=raw, record_sha256=records.digest(raw)
            ),
        )
    head = records.record(after.head, "head")
    if before is None:
        _insert(
            connection,
            "heads",
            dict(
                deployment_id=deployment,
                record=after.head,
                record_sha256=records.digest(after.head),
                **{k: head[k] for k in ("authority_sha256", "state", "revision")},
            ),
        )
    elif before.head != after.head:
        connection.execute(
            "UPDATE aep.allocation_current_heads SET state=%s,revision=%s,record=%s,record_sha256=%s WHERE deployment_id=%s",
            (head["state"], head["revision"], after.head, records.digest(after.head), deployment),
        )
    records.require(read_snapshot(connection, binding, deployment) == after)
    return after


def reconcile_denial(connection, binding, deployment, domain, raw_command):
    """Authoritative mechanics read: absent, exact bytes, or conflict; never retry."""
    records.require(type(domain) is str and domain in records.DOMAINS)
    command = records.EnrollmentCommand(raw_command).record
    records.require(command["action"] == "close")
    snapshot = read_snapshot(connection, binding, deployment)
    records.require(snapshot is not None, "allocation_current_unreserved")
    original = records.authority(snapshot.authority)["domains"][domain]
    records.require(
        command["enrollment_id"] == original["enrollment_id"]
        and command["authority_sha256"] == original["enrollment_authority_sha256"],
        "allocation_current_scope",
    )
    raw = dict(snapshot.entries).get("denial/" + domain)
    if raw is None:
        return None
    records.require(
        records.record(raw, "denial")["command"] == command, "allocation_current_conflict"
    )
    return raw
