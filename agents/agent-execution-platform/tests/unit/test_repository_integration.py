"""Review supplied independent records and raw objects, with no Git side effects."""

from dataclasses import replace
from hashlib import sha256

import pytest
from tests.unit.test_repository_result_binding import trial
from tests.unit.test_repository_tree_changes import FILE, LIMITS, snapshot

from ai_support.contracts import canonical_json, strict_json
from ai_support.repositories.integration import CombinedPins, check_combined_tree


def combined():
    source = trial()
    result = strict_json(source["result"])
    other = {
        **result,
        "checkout_id": "checkout-b",
        "assignment_digest": "8" * 64,
        "writer_quiescence_receipt_id": "joined-b",
        "changed_paths": ["second.py"],
        "artifact_digest": "7" * 64,
        "proposed_commit": "1" * 40,
        "proposed_tree": snapshot((FILE, b"app.py", b"old"), (FILE, b"second.py", b"ok"))[0],
    }
    files = [(FILE, b"app.py", b"new"), (FILE, b"second.py", b"ok")]
    prior, prior_objects = snapshot((FILE, b"app.py", b"old"))
    tree, candidate = snapshot(*files)
    integration = {
        "repository_id": "repo-a",
        "repository_manifest_id": "manifest-a",
        "run_id": "run-a",
        "target_id": "target-a",
        "base_commit": result["base_commit"],
        "expected_previous_head": "e" * 40,
        "accepted_head": None,
        "lease_epoch": 3,
        "ordered_result_ids": ["first", "second"],
        "validation_evidence_ids": ["combined-check"],
        "state": "integrating",
    }
    records = (canonical_json(result), canonical_json(other))
    pins = CombinedPins(
        manifest_digest=source["pins"].manifest_digest,
        repository_id="repo-a",
        target_id="target-a",
        target_ref="refs/heads/stable",
        current_head="e" * 40,
        current_tree=prior,
        lease_epoch=3,
        observed_head="9" * 40,
        observed_tree=tree,
        validated_head="9" * 40,
        validated_tree=tree,
        validation_evidence_ids=("combined-check",),
        ordered_results=tuple(
            (key, sha256(raw).hexdigest())
            for key, raw in zip(integration["ordered_result_ids"], records, strict=True)
        ),
    )
    return dict(
        manifest=source["manifest"],
        integration=canonical_json(integration),
        pins=pins,
        results=records,
        base_objects=source["base_objects"],
        result_objects=(
            source["observed_objects"],
            snapshot((FILE, b"app.py", b"old"), (FILE, b"second.py", b"ok"))[1],
        ),
        previous_objects=prior_objects,
        candidate_objects=candidate,
        limits=LIMITS,
    )


def refuse(args):
    with pytest.raises(ValueError, match="^Combined repository verification failed$"):
        check_combined_tree(**args)


def test_unchanged_target_and_combined_validation_cover_exact_ordered_paths():
    args = combined()
    assert check_combined_tree(**args) == ("app.py", "second.py")


@pytest.mark.parametrize(
    "field,changed",
    [
        ("current_head", "8" * 40),
        ("current_tree", "8" * 40),
        ("lease_epoch", 4),
        ("lease_epoch", True),
        ("target_id", "other"),
        ("target_ref", "refs/heads/other"),
        ("manifest_digest", "f" * 64),
        ("repository_id", "other"),
        ("observed_tree", "8" * 40),
        ("observed_head", "8" * 40),
        ("validated_tree", "8" * 40),
        ("validated_head", "8" * 40),
        ("validation_evidence_ids", ("bogus",)),
        ("ordered_results", ()),
        ("ordered_results", (("x",),)),
    ],
)
def test_every_binding_is_required(field, changed):
    args = combined()
    args["pins"] = replace(args["pins"], **{field: changed})
    refuse(args)


@pytest.mark.parametrize(
    "field,changed",
    [
        ("repository_manifest_id", "another"),
        ("run_id", "other"),
        ("repository_id", "elsewhere"),
        ("target_id", "other"),
        ("base_commit", "1" * 40),
        ("expected_previous_head", "2" * 40),
        ("accepted_head", "9" * 40),
        ("state", "failed"),
        ("state", "accepted"),
        ("state", "conflict"),
        ("lease_epoch", 4),
        ("ordered_result_ids", ["second", "first"]),
        ("validation_evidence_ids", []),
    ],
)
def test_integration_joins_are_checked_before_promotion(field, changed):
    args = combined()
    args["integration"] = canonical_json({**strict_json(args["integration"]), field: changed})
    refuse(args)


def test_no_mixed_inspection_and_no_unverified_results():
    args = combined()
    refuse({**args, "manifest": trial(mode="inspect", changed=False)["manifest"]})
    refuse({**args, "results": tuple(reversed(args["results"]))})
    refuse({**args, "results": args["results"][:1]})
    refuse({**args, "results": ()})
    refuse({**args, "pins": None})


@pytest.mark.parametrize(
    "field,changed",
    [
        ("repository_id", "other"),
        ("base_commit", "8" * 40),
        ("checkout_id", "checkout-a"),
        ("writer_quiescence_receipt_id", "joined"),
        ("changed_paths", ["app.py"]),
        ("changed_paths", ["wrong.py"]),
    ],
)
def test_wrong_scope_and_duplicate_writer_evidence_refused_even_after_pinning(field, changed):
    args = combined()
    first, second = args["results"]
    second = canonical_json({**strict_json(second), field: changed})
    args["results"] = (first, second)
    pins = args["pins"]
    args["pins"] = replace(
        pins, ordered_results=(pins.ordered_results[0], ("second", sha256(second).hexdigest()))
    )
    refuse(args)


@pytest.mark.parametrize("unexpected", [False, True])
def test_good_combined_check_cannot_mask_omitted_or_unclaimed_path(unexpected):
    args = combined()
    files = [(FILE, b"app.py", b"new")]
    if unexpected:
        files.extend([(FILE, b"other.py", b"extra"), (FILE, b"second.py", b"ok")])
    tree, objects = snapshot(*files)
    args["candidate_objects"] = objects
    args["pins"] = replace(args["pins"], observed_tree=tree, validated_tree=tree)
    refuse(args)


@pytest.mark.parametrize("mode,data", [(FILE, b"substitute"), (b"100755", b"new")])
def test_exact_paths_cannot_hide_an_unreviewed_blob_or_mode(mode, data):
    args = combined()
    tree, objects = snapshot((mode, b"app.py", data), (FILE, b"second.py", b"ok"))
    args["candidate_objects"] = objects
    args["pins"] = replace(args["pins"], observed_tree=tree, validated_tree=tree)
    refuse(args)


def test_moved_content_at_the_same_path_in_the_target_requires_a_new_review():
    args = combined()
    prior, objects = snapshot((FILE, b"app.py", b"other change"))
    args["previous_objects"] = objects
    args["pins"] = replace(args["pins"], current_tree=prior)
    refuse(args)


def test_disjoint_target_change_is_preserved():
    args = combined()
    extra = (FILE, b"unrelated", b"other change")
    prior, args["previous_objects"] = snapshot((FILE, b"app.py", b"old"), extra)
    tree, args["candidate_objects"] = snapshot(
        (FILE, b"app.py", b"new"), (FILE, b"second.py", b"ok"), extra
    )
    args["pins"] = replace(
        args["pins"], current_tree=prior, observed_tree=tree, validated_tree=tree
    )
    assert check_combined_tree(**args) == ("app.py", "second.py")


def test_malformed_ordered_pairs():
    args = combined()
    args["pins"] = replace(
        args["pins"], ordered_results=(("first",), args["pins"].ordered_results[1])
    )
    refuse(args)


def test_missing_or_reordered_object_closures():
    args = combined()
    objects = args["result_objects"]
    for value in (objects[:1], tuple(reversed(objects)), (objects[0], {})):
        refuse({**args, "result_objects": value})


def test_one_budget_covers_every_tree_and_the_original_claims():
    args = combined()
    raw = [
        args["base_objects"],
        args["previous_objects"],
        args["candidate_objects"],
        *args["result_objects"],
    ]
    # The two single-file inputs, two-file candidate and one- and two-file
    # submissions consume seven entries under one reservation.
    size = sum(len(obj) for view in raw for obj in view.values())
    assert check_combined_tree(
        **{**args, "limits": replace(LIMITS, max_entries=7, max_bytes=size)}
    ) == ("app.py", "second.py")
    for limit in (
        replace(LIMITS, max_entries=1),
        replace(LIMITS, max_entries=6),
        replace(LIMITS, max_bytes=size - 1),
    ):
        refuse({**args, "limits": limit})
