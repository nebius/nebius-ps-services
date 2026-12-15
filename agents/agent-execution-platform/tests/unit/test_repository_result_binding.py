"""Supplied independent observations, without a checkout or authority grant."""

from copy import deepcopy
from dataclasses import replace
from hashlib import sha256

import pytest
from tests.unit.test_repository_tree_changes import FILE, LIMITS, snapshot
from tests.unit.test_repository_workspace_contracts import example

from ai_support.contracts import canonical_json, strict_json
from ai_support.repositories.results import AttemptPins, check_repository_result


def digest(value):
    return sha256(canonical_json(value)).hexdigest()


def trial(*, mode="propose_changes", changed=True, format="sha1"):
    width = 40 if format == "sha1" else 64
    source, base_objects = snapshot((FILE, b"app.py", b"old"), format=format)
    tree, objects = snapshot((FILE, b"app.py", b"new" if changed else b"old"), format=format)
    commit = "b" * width
    current = "c" * width if changed else commit
    selection = example("selection", mode=mode, expected_base_commit=commit)
    entry = example(
        "entry", selection=selection, object_format=format, base_commit=commit, base_tree=source
    )
    if mode == "propose_changes":
        selection.update(target_ref="refs/heads/stable", expected_target_commit="e" * width)
        entry["target_commit"] = selection["expected_target_commit"]
    manifest = example("manifest", entries=[entry])
    del manifest["manifest_digest"]
    manifest["manifest_digest"] = digest(manifest)
    checkout = example(
        "checkout",
        repository_manifest_digest=manifest["manifest_digest"],
        base_commit=commit,
        base_tree=source,
        cleanup_state="cleanup_pending",
    )
    assignment = {
        "binding": deepcopy(checkout["binding"]),
        "task_group_id": "group",
        "assignment_digest": checkout["assignment_digest"],
        "effective_bundle_digest": "e" * 64,
        "dependencies": [],
        "objective": "Review one file",
        "repository_manifest_id": manifest["repository_manifest_id"],
        "write_claims": ["app.py"] if changed else [],
        "conflict_domains": [],
        "acceptance_ids": ["check"],
        "result_schema": "TaskResult",
        "budget_reservation_id": "budget",
    }
    result = {
        "repository_id": checkout["repository_id"],
        "assignment_digest": checkout["assignment_digest"],
        "base_commit": commit,
        "proposed_commit": current if changed else None,
        "proposed_tree": tree if changed else None,
        "changed_paths": ["app.py"] if changed else [],
        "artifact_digest": "f" * 64,
        "validation_evidence_ids": ["check-evidence"],
        "writer_quiescence_receipt_id": "joined",
        "outcome": "change" if changed else "verified_no_change",
        "checkout_id": checkout["checkout_id"],
    }
    pins = AttemptPins(
        environment_id=manifest["environment_id"],
        repository_id=checkout["repository_id"],
        attempt_id=checkout["attempt_id"],
        current_binding=canonical_json(checkout["binding"]),
        manifest_digest=manifest["manifest_digest"],
        assignment_sha256=digest(assignment),
        checkout_sha256=digest(checkout),
        quiescence_receipt_id="joined",
        artifact_digest=result["artifact_digest"],
        validation_evidence_ids=("check-evidence",),
        observed_commit=current,
        observed_tree=tree,
    )
    return dict(
        manifest=canonical_json(manifest),
        assignment=canonical_json(assignment),
        checkout=canonical_json(checkout),
        result=canonical_json(result),
        base_objects=base_objects,
        observed_objects=objects,
        limits=LIMITS,
        pins=pins,
    )


def refuse(args):
    with pytest.raises(ValueError, match="^Repository result rejected$"):
        check_repository_result(**args)


def rewrite(args, name, updates, *, repin=False):
    doc = strict_json(args[name])
    doc.update(updates)
    args[name] = canonical_json(doc)
    if repin:
        args["pins"] = replace(args["pins"], **{name + "_sha256": digest(doc)})


@pytest.mark.parametrize("format", ["sha1", "sha256"])
@pytest.mark.parametrize(
    "mode,changed", [("inspect", False), ("propose_changes", False), ("propose_changes", True)]
)
def test_joined_result(format, mode, changed):
    args = trial(mode=mode, changed=changed, format=format)
    assert check_repository_result(**args) == (("app.py",) if changed else ())


def test_inspection_cannot_submit_changes_even_when_claims_include_the_file():
    refuse(trial(mode="inspect", changed=True))


@pytest.mark.parametrize("field", list(example("checkout")["binding"]))
def test_entire_binding_must_still_be_current(field):
    args = trial()
    binding = strict_json(args["pins"].current_binding)
    if field in ("case_id", "generation"):
        binding.update(case_id="case", generation=1)
    elif type(binding[field]) is int:
        binding[field] += 1
    else:
        binding[field] += "-other"
    args["pins"] = replace(args["pins"], current_binding=canonical_json(binding))
    refuse(args)


@pytest.mark.parametrize(
    "field",
    [
        "environment_id",
        "repository_id",
        "attempt_id",
        "manifest_digest",
        "checkout_sha256",
        "assignment_sha256",
        "artifact_digest",
        "quiescence_receipt_id",
        "validation_evidence_ids",
        "observed_commit",
        "observed_tree",
    ],
)
def test_independent_owner_pins_cannot_be_substituted(field):
    args = trial()
    changed = ("different",) if field == "validation_evidence_ids" else "a" * 64
    args["pins"] = replace(args["pins"], **{field: changed})
    refuse(args)


@pytest.mark.parametrize(
    "field",
    [
        "checkout_id",
        "repository_id",
        "assignment_digest",
        "base_commit",
        "proposed_commit",
        "proposed_tree",
        "artifact_digest",
        "writer_quiescence_receipt_id",
        "validation_evidence_ids",
        "changed_paths",
    ],
)
def test_result_cannot_claim_another_attempt_or_evidence(field):
    args = trial()
    original = strict_json(args["result"])[field]
    new = ["other"] if type(original) is list else "9" * len(original)
    rewrite(args, "result", {field: new})
    refuse(args)


@pytest.mark.parametrize(
    "field",
    [
        "repository_manifest_id",
        "repository_manifest_digest",
        "repository_id",
        "assignment_digest",
        "attempt_id",
        "base_commit",
        "base_tree",
        "checkout_id",
    ],
)
def test_even_a_pinned_checkout_must_match_assignment_and_result(field):
    args = trial()
    original = strict_json(args["checkout"])[field]
    rewrite(args, "checkout", {field: "1" * len(original)}, repin=True)
    refuse(args)


@pytest.mark.parametrize("name", ["assignment", "checkout", "manifest", "result"])
def test_closed_canonical_bytes(name):
    args = trial()
    original = args[name]
    for invalid in [
        b" " + original,
        original + b"\n",
        b"{}",
        b'{"a":1,"a":2}',
        b"\xff",
        None,
        bytearray(original),
    ]:
        refuse({**args, name: invalid})


def test_original_manifest_content_and_file_claims_are_recomputed():
    args = trial()
    manifest = strict_json(args["manifest"])
    manifest["entries"][0]["connection_revision"] += 1
    refuse({**args, "manifest": canonical_json(manifest)})
    rewrite(args, "assignment", {"write_claims": ["other"]}, repin=True)
    refuse(args)


def test_result_requires_the_actual_tree_contents_for_both_sides():
    for changed in [False, True]:
        args = trial(changed=changed)
        for key in ("base_objects", "observed_objects"):
            refuse({**args, key: {}})


def rebind_entries(args, entries):
    manifest = strict_json(args["manifest"])
    manifest["entries"] = entries
    del manifest["manifest_digest"]
    manifest["manifest_digest"] = digest(manifest)
    args["manifest"] = canonical_json(manifest)
    args["pins"] = replace(args["pins"], manifest_digest=manifest["manifest_digest"])
    rewrite(
        args, "checkout", {"repository_manifest_digest": manifest["manifest_digest"]}, repin=True
    )


@pytest.mark.parametrize("name", ["assignment", "checkout"])
def test_pinned_projections_are_stale_even_when_task_and_run_are_the_same(name):
    args = trial()
    stale = strict_json(args[name])["binding"]
    stale["execution_epoch"] += 1
    rewrite(args, name, {"binding": stale}, repin=True)
    refuse(args)


def test_mixed_manifest_is_selected_by_exact_repository_and_mode():
    args = trial()
    change = strict_json(args["manifest"])["entries"][0]
    read = strict_json(trial(mode="inspect", changed=False)["manifest"])["entries"][0]
    read["selection"]["repository_id"] = "other"
    rebind_entries(args, [read, change])
    assert check_repository_result(**args) == ("app.py",)
    rebind_entries(args, [read])
    refuse(args)
    rebind_entries(args, [change, change])
    refuse(args)


@pytest.mark.parametrize(
    "name,field", [("assignment", "objective"), ("checkout", "execution_workspace_id")]
)
def test_projection_hash_includes_non_identity_fields(name, field):
    args = trial()
    rewrite(args, name, {field: "different"})
    refuse(args)


@pytest.mark.parametrize(
    "pin,value",
    [
        ("validation_evidence_ids", ()),
        ("validation_evidence_ids", ["check-evidence"]),
        ("validation_evidence_ids", (" ",)),
        ("attempt_id", " "),
        ("observed_commit", "0" * 40),
        ("observed_tree", "f" * 64),
        ("observed_commit", "f" * 40 + "\n"),
        ("observed_commit", "b" * 40),
    ],
)
def test_invalid_independent_observations(pin, value):
    args = trial()
    args["pins"] = replace(args["pins"], **{pin: value})
    refuse(args)


def test_missing_independent_observations():
    args = trial()
    args["pins"] = None
    refuse(args)


@pytest.mark.parametrize("mode", ["propose_changes", "inspect"])
def test_no_change_cannot_hide_a_new_commit_even_without_a_tree_change(mode):
    args = trial(mode=mode, changed=False)
    args["pins"] = replace(args["pins"], observed_commit="d" * 40)
    refuse(args)


@pytest.mark.parametrize("changed", [False, True])
def test_null_target_object_is_not_an_existing_branch(changed):
    args = trial(changed=changed)
    entry = strict_json(args["manifest"])["entries"][0]
    entry["target_commit"] = entry["selection"]["expected_target_commit"] = "0" * 40
    rebind_entries(args, [entry])
    refuse(args)


def test_bad_target_in_the_other_entry_invalidates_the_pinned_manifest():
    args = trial(mode="inspect", changed=False)
    read = strict_json(args["manifest"])["entries"][0]
    other = strict_json(trial()["manifest"])["entries"][0]
    other["selection"]["repository_id"] = "second"
    other["selection"]["expected_target_commit"] = other["target_commit"] = "0" * 40
    rebind_entries(args, [read, other])
    refuse(args)
