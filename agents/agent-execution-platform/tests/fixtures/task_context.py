"""Labelled synthetic original-owner records; never producer authentication."""

import base64
import hashlib
import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

from ai_support.contracts import canonical_json

ROOT = Path(__file__).resolve().parents[2]
RELEASE = {
    "accepted_admissions_lifetime": 1024,
    "active_claims": 40,
    "citation_bindings": 10000,
    "claim_characters": 2000,
    "claims_per_proposal": 40,
    "closure_dependencies": 10000,
    "closure_edges": 10000,
    "closure_members": 10000,
    "closure_metadata_bytes": 16777216,
    "evidence_refs_per_claim": 20,
    "head_byte_field_bytes": 1048576,
    "idempotency_key_max_characters": 128,
    "immutable_metadata_bytes_lifetime": 268435456,
    "inherited_levels": 32,
    "json_depth": 32,
    "json_nodes": 100000,
    "proposal_canonical_bytes": 1048576,
    "proposal_original_bytes": 1048576,
    "receipt_bytes": 16384,
    "supersessions_per_proposal": 40,
}
SCOPE = (
    "tenant_id",
    "application_project_id",
    "run_id",
    "task_id",
    "principal_id",
    "execution_epoch",
    "recovery_generation",
)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def un64(raw):
    return base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))


def reseal(record, name, value):
    raw = canonical_json(value) if type(value) is not bytes else value
    record[name + "_bytes"] = b64(raw)
    record[name + "_sha256"] = sha(raw)
    return raw


def claim(identity="claim-a", *, kind="hypothesis", refs=()):
    return {
        "claim_id": identity,
        "kind": kind,
        "text": "Synthetic unverified finding",
        "evidence_refs": list(refs),
        "assessment": "unverified",
    }


def proposal(*claims, revision=0, supersedes=()):
    return {
        "schema_version": 1,
        "expected_revision": revision,
        "claims": list(claims),
        "supersedes_claim_ids": list(supersedes),
    }


def documents(*, scope=None, deadline="2099-01-01T00:00:00Z", evidence=True):
    originals = {
        row["name"]: row["value"]
        for row in json.loads((ROOT / "docs/contracts/fixtures/domain.json").read_bytes())[
            "fixtures"
        ]
    }
    launch = deepcopy(originals["TaskLaunch-valid"])
    binding = launch["binding"]
    if scope is not None:
        binding.update(scope)
    launch["budget"]["deadline"] = deadline
    selected = {name: binding[name] for name in SCOPE}
    head = {
        "schema_version": 1,
        "scope": selected,
        "permission_receipt_id": "synthetic-permission-custody",
        "authorization_epoch": 0,
        "cancellation_generation": 0,
        "context_revision": 0,
        "progress_sequence": 0,
        "producer_execution_id": "synthetic-collector",
        "input_manifest_id": launch["input_manifest_id"],
        "input_sealed_revision": 0,
        "checkpoint_reference": None,
        "closed": False,
        "active_claim_ids": [],
        "accepted_admissions": 0,
        "retained_metadata_bytes": 0,
    }
    reseal(head, "original_launch", launch)
    reseal(head, "current_binding", binding)
    reseal(head, "permission_receipt", {"fixture_only": "no permission semantics"})
    reseal(head, "original_bounds", RELEASE)
    reseal(head, "current_bounds", RELEASE)
    immutable = {name: selected[name] for name in SCOPE[:5]} | {
        "schema_version": 1,
        "original_launch_sha256": head["original_launch_sha256"],
        "original_bounds_sha256": head["original_bounds_sha256"],
    }
    head["retained_metadata_bytes"] = (
        len(un64(head["original_launch_bytes"]))
        + len(un64(head["original_bounds_bytes"]))
        + 2 * len(canonical_json(immutable))
    )
    root = {
        "input_id": "root-a",
        "original_bytes_sha256": sha(b"synthetic supplied input"),
        "wire_position": 0,
        "trust_channel": "user",
    }
    receipt = {
        "schema_version": 1,
        "receipt_id": "input-a",
        "scope": deepcopy(selected),
        "producer_execution_id": head["producer_execution_id"],
        "binding_bytes": head["current_binding_bytes"],
        "binding_sha256": head["current_binding_sha256"],
        "launch_sha256": head["original_launch_sha256"],
        "input_manifest_id": head["input_manifest_id"],
        "collector_profile_sha256": "c" * 64,
        "ordered_roots": [root],
        "dependencies": [],
        "membership_edges": [],
        "inherited_receipts": [],
        "citation_bindings": [],
        "sealed_revision": 0,
    }
    if evidence:
        reference = {
            "issuer_id": "synthetic-issuer",
            "domain": "knowledge",
            "tenant_id": selected["tenant_id"],
            "application_project_id": selected["application_project_id"],
            "object_id": "source-original",
            "revision_id": "r1",
            "content_digest": "d" * 64,
            "authorization_dependency_id": "synthetic-observation",
            "authorization_epoch": 9,
            "recorded_from_seq": 1,
            "recovery_generation": "foreign-recovery",
        }
        receipt["dependencies"] = [
            {"dependency_id": "dep-a", "reference": reference, "producer_manifest_id": None}
        ]
        receipt["membership_edges"] = [{"from_id": "root-a", "to_id": "dep-a"}]
        receipt["citation_bindings"] = [{"evidence_ref": "source-a", "dependency_id": "dep-a"}]
    reseal(
        receipt,
        "input_manifest",
        {
            "schema_version": 1,
            "input_manifest_id": receipt["input_manifest_id"],
            "producer_execution_id": receipt["producer_execution_id"],
            "binding_sha256": receipt["binding_sha256"],
            "ordered_inputs": receipt["ordered_roots"],
        },
    )
    return SimpleNamespace(head=head, receipt=receipt, launch=launch)


def indexed_members(receipt):
    """Independent literal index oracle for fixture originals, including parents."""
    result = {}
    seen = set()
    pending = [receipt]
    while pending:
        row = pending.pop()
        pin = sha(canonical_json(row))
        if pin in seen:
            continue
        seen.add(pin)
        groups = (
            ("root", "input_id", row["ordered_roots"]),
            ("dependency", "dependency_id", row["dependencies"]),
            ("inherited_receipt", "receipt_id", row["inherited_receipts"]),
        )
        for kind, identifier, values in groups:
            for value in values:
                fields = [
                    "aep.task-context-member.v1",
                    *[str(row["scope"][key]) for key in SCOPE],
                    row["receipt_id"],
                    pin,
                    value[identifier],
                ]
                framed = b"".join(
                    len(part.encode()).to_bytes(8, "big") + part.encode() for part in fields
                )
                member = sha(framed)
                raw = canonical_json(value)
                metadata = {
                    "member_id": member,
                    "source_scope": deepcopy(row["scope"]),
                    "source_receipt_id": row["receipt_id"],
                    "source_receipt_sha256": pin,
                    "local_node_id": value[identifier],
                    "member_kind": kind,
                    "member_sha256": sha(raw),
                }
                result[member] = (metadata, raw)
        pending.extend(
            json.loads(un64(parent["original_receipt_bytes"]))
            for parent in row["inherited_receipts"]
        )
    return result


def inherited(child, parent, *, alias=False):
    raw = canonical_json(parent)
    child["inherited_receipts"].append(
        {
            "receipt_id": parent["receipt_id"],
            "original_bytes_sha256": sha(raw),
            "original_receipt_bytes": b64(raw),
        }
    )
    child["membership_edges"].append(
        {"from_id": child["ordered_roots"][0]["input_id"], "to_id": parent["receipt_id"]}
    )
    if alias:
        dependency = deepcopy(parent["dependencies"][0])
        dependency["dependency_id"] = "inherited-alias"
        child["dependencies"].append(dependency)
        child["membership_edges"].append(
            {"from_id": child["ordered_roots"][0]["input_id"], "to_id": "inherited-alias"}
        )
        child["citation_bindings"].append(
            {"evidence_ref": "parent-source", "dependency_id": "inherited-alias"}
        )


def stored_row(table, row):
    """Independent accounting over actual fields; no product charging helper."""
    row = dict(row)
    projection = {key: value for key, value in row.items() if type(value) is not bytes}
    metadata = canonical_json(projection)
    row["metadata_bytes"] = metadata
    row["counted_bytes"] = sum(len(value) for value in row.values() if type(value) is bytes) + len(
        metadata
    )
    return row


def seed(connection, docs):
    """Explicit fixture-only owner inserts, under the caller's existing scope."""
    from psycopg import sql
    from psycopg.types.json import Jsonb

    key = {name: docs.head["scope"][name] for name in SCOPE[:5]}

    def insert(table, row):
        columns = list(row)
        values = [
            Jsonb(row[name]) if type(row[name]) in (dict, list) else row[name] for name in columns
        ]
        connection.execute(
            sql.SQL("INSERT INTO aep.{} ({}) VALUES ({})").format(
                sql.Identifier(table),
                sql.SQL(",").join(map(sql.Identifier, columns)),
                sql.SQL(",").join(sql.Placeholder() for _ in columns),
            ),
            values,
        )

    byte_fields = {
        "original_launch_bytes",
        "current_binding_bytes",
        "permission_receipt_bytes",
        "original_bounds_bytes",
        "current_bounds_bytes",
    }
    payload = {name: value for name, value in docs.head.items() if name not in byte_fields}
    assert set(payload) == set(docs.head) - byte_fields
    assert type(payload["retained_metadata_bytes"]) is int
    head_row = key | {"payload": payload}
    for name in (
        "original_launch",
        "current_binding",
        "permission_receipt",
        "original_bounds",
        "current_bounds",
    ):
        head_row[name + "_bytes"] = un64(docs.head[name + "_bytes"])
    head_row["original_metadata_bytes"] = canonical_json(
        key
        | {
            "schema_version": 1,
            "original_launch_sha256": docs.head["original_launch_sha256"],
            "original_bounds_sha256": docs.head["original_bounds_sha256"],
        }
    )
    insert("task_context_heads", head_row)
    raw = canonical_json(docs.receipt)
    payload = {
        k: v for k, v in docs.receipt.items() if k not in ("binding_bytes", "input_manifest_bytes")
    } | {"original_receipt_sha256": sha(raw)}
    row = stored_row(
        "task_context_input_receipts",
        key
        | {
            "receipt_id": docs.receipt["receipt_id"],
            "payload": payload,
            "original_receipt_bytes": raw,
            "binding_bytes": un64(docs.receipt["binding_bytes"]),
            "input_manifest_bytes": un64(docs.receipt["input_manifest_bytes"]),
        },
    )
    sealed_row = row
    delta = row["counted_bytes"]
    for metadata, raw in indexed_members(docs.receipt).values():
        row = stored_row(
            "task_context_input_members",
            key | {"receipt_id": docs.receipt["receipt_id"], **metadata, "member_bytes": raw},
        )
        insert("task_context_input_members", row)
        delta += row["counted_bytes"]
    # The immutable original is inserted last, after its deferred-FK index.
    insert("task_context_input_receipts", sealed_row)
    docs.head["retained_metadata_bytes"] += delta
    connection.execute(
        "UPDATE aep.task_context_heads SET payload=jsonb_set(payload,'{retained_metadata_bytes}',to_jsonb(%s::bigint)) WHERE tenant_id=%s AND application_project_id=%s AND run_id=%s AND task_id=%s AND principal_id=%s",
        (docs.head["retained_metadata_bytes"], *key.values()),
    )
