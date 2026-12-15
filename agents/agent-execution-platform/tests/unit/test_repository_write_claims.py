"""Original-schema tests for the private exact-file repository claim profile."""

import json
import math
from dataclasses import FrozenInstanceError, fields, replace
from hashlib import sha256
from pathlib import Path
from threading import Event

import pytest

from ai_support.contracts import canonical_json
from ai_support.repositories.write_claims import (
    AliasEntry,
    ChangeInventory,
    ClaimExpectation,
    ClaimInspection,
    ClaimRecord,
    ClaimSnapshot,
    TreeEntry,
    TreeInventory,
    _inspect_repository_claims,
)

H = "a" * 64
BASE = "b" * 40
RESULT = "c" * 40


@pytest.fixture(scope="module")
def schema():
    return (Path(__file__).parents[2] / "docs/contracts/schemas/domain.schema.json").read_bytes()


def binding(**changes):
    return {
        "tenant_id": "tenant",
        "case_id": None,
        "generation": None,
        "task_id": "task",
        "objective_revision": 1,
        "execution_epoch": 1,
        "recovery_generation": "recovery",
        "principal_id": "principal",
        "audience_id": "audience",
        "application_project_id": "project",
        "project_authorization_revision": 1,
        "run_id": "run",
        **changes,
    }


def repin(record, *, assignment=None, manifest=None, expected_binding=None):
    a = canonical_json(assignment) if assignment is not None else record.assignment_json
    m = canonical_json(manifest) if manifest is not None else record.manifest_json
    e = replace(
        record.expected,
        assignment_sha256=sha256(a).hexdigest(),
        manifest_sha256=sha256(m).hexdigest(),
        binding_json=record.expected.binding_json
        if expected_binding is None
        else canonical_json(expected_binding),
    )
    return ClaimRecord(e, a, m)


def manifest_digest(manifest):
    unsigned = {k: v for k, v in manifest.items() if k != "manifest_digest"}
    return {**unsigned, "manifest_digest": sha256(canonical_json(unsigned)).hexdigest()}


def claim(
    name="subject",
    paths=("src/a.py",),
    domains=(),
    *,
    required=(),
    repository="repo",
    environment="env",
    connection="connection",
    resource="resource",
    mode="propose_changes",
    object_format="sha1",
    bind=None,
):
    bind = binding() if bind is None else bind
    width = 40 if object_format == "sha1" else 64
    selection = {
        "repository_id": repository,
        "repository_revision": 1,
        "base_ref": "refs/heads/main",
        "expected_base_commit": "1" * width,
        "mode": mode,
    }
    entry = {
        "selection": selection,
        "repository_resource_id": resource,
        "repository_resource_revision": 1,
        "connection_id": connection,
        "connection_revision": 1,
        "object_format": object_format,
        "base_commit": "1" * width,
        "base_tree": "b" * width,
    }
    if mode == "propose_changes":
        selection.update(target_ref="refs/heads/topic", expected_target_commit="2" * width)
        entry["target_commit"] = "2" * width
    manifest = manifest_digest(
        {
            "repository_manifest_id": "manifest",
            "tenant_id": bind["tenant_id"],
            "application_project_id": bind["application_project_id"],
            "environment_id": environment,
            "run_id": bind["run_id"],
            "entries": [entry],
        }
    )
    assignment = {
        "binding": bind,
        "task_group_id": "group",
        "assignment_digest": "d" * 64,
        "effective_bundle_digest": H,
        "dependencies": [],
        "objective": "Prepare bounded work.",
        "repository_manifest_id": "manifest",
        "write_claims": list(paths),
        "conflict_domains": list(domains),
        "acceptance_ids": ["acceptance"],
        "result_schema": "result",
        "budget_reservation_id": "budget",
    }
    a, m = canonical_json(assignment), canonical_json(manifest)
    return ClaimRecord(
        ClaimExpectation(
            name,
            canonical_json(bind),
            sha256(a).hexdigest(),
            sha256(m).hexdigest(),
            tuple(required),
        ),
        a,
        m,
    )


def alias(record, identity="physical"):
    manifest = json.loads(record.manifest_json)
    entry = manifest["entries"][0]
    return AliasEntry(
        manifest["environment_id"],
        entry["connection_id"],
        entry["connection_revision"],
        entry["repository_resource_id"],
        entry["repository_resource_revision"],
        identity,
        H if identity is not None else None,
    )


def snapshot(peers=(), aliases=(), **changes):
    return ClaimSnapshot(
        "owner", 1, "tenant", "project", True, True, tuple(aliases), tuple(peers), **changes
    )


def tree(paths=(), *, tree_id=BASE, complete=True, evidence=H):
    return TreeInventory(tree_id, complete, evidence, tuple(TreeEntry(p, "regular") for p in paths))


def inspect(schema, *, subject=None, state=None, inventory=None, change=None, event=None):
    return _inspect_repository_claims(
        subject=claim() if subject is None else subject,
        snapshot=snapshot() if state is None else state,
        base_tree=tree() if inventory is None else inventory,
        change=change,
        schema_bytes=schema,
        cancel_event=Event() if event is None else event,
    )


def error(code):
    return pytest.raises(ValueError, match="^repository_claims_" + code + "$")


def test_unknown_single_writer_is_exclusive_without_claiming_alias_independence(schema):
    result = inspect(schema)
    assert result.disposition == "compatible"
    assert result.comparison_mode == "exclusive"
    assert result.canonical_repository_id is None
    assert result.reason_codes == result.conflicting_claim_ids == ()
    assert result.qualified_for_runtime is False
    assert result.assignment_digest == "d" * 64
    assert result.assignment_sha256 == claim().expected.assignment_sha256


@pytest.mark.parametrize(
    "subject_path,peer_path,conflicts",
    [
        ("a", "a", True),
        ("a", "a/b", True),
        ("a/b", "a", True),
        ("a", "ab", False),
        ("src/a", "src/b", False),
        ("A/x", "a/y", True),
        ("top/A/x", "top/a/y", True),
        (".config/a.py", ".config/b.py", False),
    ],
)
def test_same_physical_repository_path_relations(schema, subject_path, peer_path, conflicts):
    subject = claim(paths=(subject_path,))
    peer = claim(
        "peer",
        (peer_path,),
        environment="other-env",
        connection="other-connection",
        resource="other-resource",
        bind=binding(run_id="older-run", execution_epoch=7),
    )
    state = snapshot((peer,), (alias(subject), alias(peer)))
    result = inspect(schema, subject=subject, state=state)
    assert result.comparison_mode == "resolved"
    assert result.reason_codes == (("path_conflict",) if conflicts else ())
    assert result.conflicting_claim_ids == (("peer",) if conflicts else ())


def test_distinct_physical_repositories_still_share_exact_domains(schema):
    subject = claim(domains=("shared",))
    peer = claim("peer", domains=("shared",), resource="other")
    result = inspect(
        schema,
        subject=subject,
        state=snapshot((peer,), (alias(subject, "one"), alias(peer, "two"))),
    )
    assert result.reason_codes == ("domain_conflict",)
    assert result.conflicting_claim_ids == ("peer",)
    peer = claim("peer", resource="other")
    assert (
        inspect(
            schema,
            subject=subject,
            state=snapshot((peer,), (alias(subject, "one"), alias(peer, "two"))),
        ).disposition
        == "compatible"
    )


@pytest.mark.parametrize("mode", ["missing", "null", "revision", "incomplete"])
def test_unresolved_alias_relation_blocks_disjoint_writers(schema, mode):
    subject, peer = claim(paths=("left",)), claim("peer", ("right",), resource="other")
    entries = [alias(subject)]
    if mode == "null":
        entries.append(alias(peer, None))
    elif mode == "revision":
        entries.append(replace(alias(peer), repository_resource_revision=2))
    elif mode == "incomplete":
        entries.append(alias(peer))
    state = snapshot((peer,), entries)
    if mode == "incomplete":
        state = replace(state, aliases_complete=False)
    result = inspect(schema, subject=subject, state=state)
    assert result.reason_codes == ("alias_unknown",)
    assert result.comparison_mode == "exclusive"
    assert result.conflicting_claim_ids == ("peer",)


def test_empty_claims_have_only_explicit_domain_conflicts(schema):
    subject = claim(paths=(), domains=("domain",), mode="inspect")
    peer = claim("peer", domains=("domain",))
    result = inspect(schema, subject=subject, state=snapshot((peer,)))
    assert result.reason_codes == ("domain_conflict",)
    assert result.comparison_mode == "read_only"
    no_change = ChangeInventory(BASE, BASE, True, H, ())
    assert inspect(schema, subject=subject, change=no_change).coverage == "covered"
    changed = ChangeInventory(BASE, RESULT, True, H, ("new",))
    result = inspect(schema, subject=subject, change=changed)
    assert result.coverage == "uncovered" and result.uncovered_paths == ("new",)


def test_exact_coverage_includes_deletions_and_both_rename_sides(schema):
    subject = claim(paths=("old", "new", "gone", "src"))
    changed = ChangeInventory(BASE, RESULT, True, H, ("new", "old", "gone", "src/a.py"))
    result = inspect(schema, subject=subject, inventory=tree(("old", "gone")), change=changed)
    assert result.uncovered_paths == ("src/a.py",)
    assert result.reason_codes == ("uncovered_changes",)
    covered = replace(changed, changed_paths=("old", "gone", "new"))
    assert inspect(schema, subject=subject, change=covered).coverage == "covered"


def test_all_reasons_and_peer_ids_are_complete_and_ordered(schema):
    subject = claim(paths=("a",), domains=("domain",))
    known = claim("z", ("a/b",), ("domain",))
    unknown = claim("a", ("unrelated",), resource="unknown")
    state = replace(snapshot((known, unknown), (alias(subject),)), roster_complete=False)
    result = inspect(
        schema,
        subject=subject,
        state=state,
        inventory=tree(complete=False, evidence=None),
        change=ChangeInventory(BASE, RESULT, False, None, ("new",)),
    )
    assert result.reason_codes == (
        "roster_incomplete",
        "tree_incomplete",
        "alias_unknown",
        "domain_conflict",
        "path_conflict",
        "changes_incomplete",
    )
    assert result.conflicting_claim_ids == ("a", "z")
    assert result.coverage == "unknown" and result.uncovered_paths == ()


@pytest.mark.parametrize(
    "bad",
    [
        "/a",
        "a/",
        "a//b",
        ".",
        "..",
        "./a",
        "a/../b",
        "a/./b",
        "a\\b",
        "a%b",
        "C:/a",
        "a b",
        "a\t",
        "a\x00",
        "a\x7f",
        "é",
        "*",
        "a?",
        "[ab]",
    ],
)
def test_literal_path_grammar_rejects_unsupported_spellings(schema, bad):
    with error("path"):
        inspect(schema, subject=claim(paths=(bad,)))
    with error("path"):
        inspect(schema, inventory=tree((bad,)))


def test_normal_dotted_paths_and_structural_claims_are_literal(schema):
    subject = claim(paths=("a", "a/b", ".config/module.test.py", "x-y_z"))
    result = inspect(schema, subject=subject)
    assert result.write_claims == (".config/module.test.py", "a", "a/b", "x-y_z")
    with error("tree"):
        inspect(schema, inventory=tree(("a/b", "a")))
    with error("tree"):
        inspect(schema, inventory=tree(("a", "a/b")))


@pytest.mark.parametrize("where", ["claims", "tree", "union", "change"])
def test_case_fold_prefix_aliases_never_normalize(schema, where):
    kwargs = {}
    if where == "claims":
        kwargs["subject"] = claim(paths=("A/x", "a/y"))
    elif where == "tree":
        kwargs["inventory"] = tree(("A/x", "a/y"))
    elif where == "union":
        kwargs.update(subject=claim(paths=("a/y",)), inventory=tree(("A/x",)))
    else:
        kwargs.update(
            subject=claim(paths=("A/x",)),
            inventory=tree(("A/x",)),
            change=ChangeInventory(BASE, RESULT, True, H, ("A/x", "a/x")),
        )
    with error("path"):
        inspect(schema, **kwargs)


@pytest.mark.parametrize("kind", ["symlink", "gitlink"])
def test_unclaimed_unsupported_tree_entries_are_not_hidden(schema, kind):
    with error("profile"):
        inspect(schema, inventory=replace(tree(), entries=(TreeEntry("unclaimed", kind),)))


def test_all_peers_are_validated_even_after_ordinary_conflict(schema):
    first = claim("first")
    bad = claim("last", ("bad//path",))
    with error("path"):
        inspect(schema, state=replace(snapshot((first, bad)), roster_complete=False))


@pytest.mark.parametrize(
    "field,value",
    [
        ("tenant_id", "other"),
        ("application_project_id", "other"),
        ("run_id", "other"),
        ("case_id", "other_case"),
        ("generation", 2),
        ("task_id", "other"),
        ("objective_revision", 2),
        ("execution_epoch", 2),
        ("recovery_generation", "other"),
        ("principal_id", "other"),
        ("audience_id", "other"),
        ("project_authorization_revision", 2),
    ],
)
def test_complete_expected_binding_join(schema, field, value):
    original = binding(case_id="case", generation=1)
    subject = claim(bind=original)
    subject = replace(
        subject,
        expected=replace(subject.expected, binding_json=canonical_json({**original, field: value})),
    )
    with error("binding"):
        inspect(schema, subject=subject)


def test_original_byte_pins_and_manifest_hash_have_distinct_diagnostics(schema):
    subject = claim()
    with error("pin"):
        inspect(
            schema,
            subject=replace(
                subject, expected=replace(subject.expected, assignment_sha256="0" * 64)
            ),
        )
    manifest = json.loads(subject.manifest_json)
    manifest["manifest_digest"] = "0" * 64
    with error("manifest"):
        inspect(schema, subject=repin(subject, manifest=manifest))
    assignment = json.loads(subject.assignment_json)
    assignment["repository_manifest_id"] = "different"
    with error("binding"):
        inspect(schema, subject=repin(subject, assignment=assignment))


@pytest.mark.parametrize("member", ["base_commit", "target_commit"])
def test_selected_and_resolved_commit_must_match(schema, member):
    subject = claim()
    manifest = json.loads(subject.manifest_json)
    manifest["entries"][0][member] = "3" * 40
    with error("manifest"):
        inspect(schema, subject=repin(subject, manifest=manifest_digest(manifest)))


def test_sha256_object_format_and_wrong_tree_width(schema):
    subject = claim(object_format="sha256")
    assert inspect(schema, subject=subject, inventory=tree(tree_id="b" * 64)).base_tree == "b" * 64
    with error("tree"):
        inspect(schema, subject=subject)
    with error("change"):
        inspect(
            schema,
            subject=subject,
            inventory=tree(tree_id="b" * 64),
            change=ChangeInventory("b" * 64, RESULT, True, H, ("new",)),
        )


def test_profiles_and_public_schema_uniqueness(schema):
    subject = claim()
    manifest = json.loads(subject.manifest_json)
    second = json.loads(claim(repository="other", resource="other").manifest_json)["entries"][0]
    manifest["entries"].append(second)
    with error("profile"):
        inspect(schema, subject=repin(subject, manifest=manifest_digest(manifest)))
    with error("profile"):
        inspect(schema, subject=claim(mode="inspect"))
    with error("schema"):
        inspect(schema, subject=claim(paths=("same", "same")))
    with error("schema"):
        inspect(schema, subject=claim(domains=("same", "same")))


def test_private_duplicates_and_required_domains(schema):
    with error("duplicate"):
        inspect(schema, state=snapshot((claim("subject"),)))
    with error("duplicate"):
        inspect(schema, state=snapshot((claim("peer"), claim("peer"))))
    with error("duplicate"):
        inspect(schema, state=snapshot(aliases=(alias(claim()), alias(claim()))))
    with error("duplicate"):
        inspect(schema, inventory=tree(("same", "same")))
    with error("duplicate"):
        inspect(schema, change=ChangeInventory(BASE, RESULT, True, H, ("same", "same")))
    with error("duplicate"):
        inspect(schema, subject=claim(required=("same", "same")))
    with error("domains"):
        inspect(schema, state=snapshot((claim("peer", required=("missing",)),)))
    with error("input"):
        inspect(schema, subject=claim(domains=("hidden\ncontrol",)))


def test_same_assignment_under_distinct_claim_ids_remains_an_obligation(schema):
    subject = claim()
    peer = replace(subject, expected=replace(subject.expected, claim_id="prior_attempt"))
    result = inspect(schema, subject=subject, state=snapshot((peer,), (alias(subject),)))
    assert result.reason_codes == ("path_conflict",)
    assert result.conflicting_claim_ids == ("prior_attempt",)


@pytest.mark.parametrize(
    "changes,code",
    [
        ({"complete": True, "evidence_sha256": None}, "tree"),
        ({"tree_id": "x" * 40}, "tree"),
        ({"tree_id": RESULT}, "tree"),
    ],
)
def test_invalid_base_inventory(schema, changes, code):
    with error(code):
        inspect(schema, inventory=replace(tree(), **changes))


@pytest.mark.parametrize(
    "change",
    [
        ChangeInventory(BASE, BASE, True, H, ("a",)),
        ChangeInventory(BASE, RESULT, True, H, ()),
        ChangeInventory(BASE, RESULT, True, None, ("a",)),
        ChangeInventory(RESULT, BASE, True, H, ("a",)),
    ],
)
def test_complete_change_inventory_consistency(schema, change):
    with error("change"):
        inspect(schema, change=change)


def test_incomplete_empty_inventory_does_not_prove_no_change(schema):
    result = inspect(
        schema,
        state=replace(snapshot(), roster_complete=False),
        change=ChangeInventory(BASE, BASE, False, None, ()),
    )
    assert result.reason_codes == ("roster_incomplete", "changes_incomplete")
    assert result.conflicting_claim_ids == () and result.coverage == "unknown"


@pytest.mark.parametrize(
    "mode,code",
    [
        ("whitespace", "canonical"),
        ("duplicate", "json"),
        ("unknown", "schema"),
        ("nonfinite", "json"),
        ("depth", "json"),
        ("invalid_utf8", "json"),
    ],
)
def test_original_json_failure_boundaries(schema, mode, code):
    subject = claim()
    if mode == "whitespace":
        raw = b" " + subject.assignment_json
    elif mode == "duplicate":
        raw = b'{"x":1,"x":2}'
    elif mode == "unknown":
        raw = canonical_json({**json.loads(subject.assignment_json), "extra": 1})
    elif mode == "nonfinite":
        raw = b'{"x":NaN}'
    elif mode == "depth":
        raw = b"[" * 34 + b"0" + b"]" * 34
    else:
        raw = bytes([255])
    subject = replace(subject, assignment_json=raw)
    with error(code):
        inspect(schema, subject=subject)


def test_schema_pin_is_exact_and_checked_after_outer_bounds(schema):
    with error("schema_bytes"):
        inspect(schema[:-1])
    with error("schema_bytes"):
        inspect(b" " + schema[1:])
    with error("bounds"):
        inspect(b"bad", state=replace(snapshot(), revision=0))


@pytest.mark.parametrize("value", [True, 0, 9007199254740992])
def test_snapshot_revision_exact_integer_and_range(schema, value):
    with error("input" if value is True else "bounds"):
        inspect(schema, state=replace(snapshot(), revision=value))


def test_known_alias_requires_evidence_and_exact_type(schema):
    with error("input"):
        inspect(schema, state=snapshot(aliases=(replace(alias(claim()), evidence_sha256=None),)))
    with error("input"):
        inspect(schema, state=replace(snapshot(), peers=[]))
    with error("input"):
        inspect(schema, inventory=tree((chr(0xD800),)))


def test_hostile_metaclass_has_no_equality_hash_or_callback_execution(schema):
    called = []

    class Hostile(type):
        def __hash__(cls):
            called.append("hash")
            raise AssertionError("untrusted hash")

        def __eq__(cls, other):
            called.append("eq")
            raise AssertionError("untrusted equality")

    class Foreign(metaclass=Hostile):
        def is_set(self):
            called.append("callback")
            raise AssertionError("untrusted event")

    for kwargs in (
        {"subject": Foreign()},
        {"event": Foreign()},
        {"state": replace(snapshot(), scope_owner_id=Foreign())},
        {"inventory": replace(tree(), entries=(Foreign(),))},
    ):
        with error("input"):
            inspect(schema, **kwargs)
    assert called == []


def test_immutable_records_and_original_order_fingerprint(schema):
    subject = claim(paths=("z", "a"), domains=("z", "a"))
    result = inspect(schema, subject=subject)
    assert result.write_claims == result.conflict_domains == ("a", "z")
    assert type(result) is ClaimInspection
    with pytest.raises(FrozenInstanceError):
        result.disposition = "blocked"
    assert not hasattr(result, "__dict__")
    assert "src" not in repr(result) and "repository_id" not in repr(result)
    reversed_subject = claim(paths=("a", "z"), domains=("a", "z"))
    reversed_result = inspect(schema, subject=reversed_subject)
    assert result.input_fingerprint != reversed_result.input_fingerprint
    assert result.write_claims == reversed_result.write_claims
    assert inspect(schema, subject=subject) == result


@pytest.mark.parametrize(
    "part",
    [
        "revision",
        "owner",
        "tree_evidence",
        "alias_evidence",
        "required",
        "peer",
        "assignment_digest",
        "complete",
    ],
)
def test_fingerprint_retains_meaningful_observations(schema, part):
    subject = claim(domains=("domain",))
    state = snapshot(aliases=(alias(subject),))
    inventory = tree()
    before = inspect(schema, subject=subject, state=state, inventory=inventory)
    if part == "revision":
        state = replace(state, revision=2)
    elif part == "owner":
        state = replace(state, scope_owner_id="other_owner")
    elif part == "tree_evidence":
        inventory = replace(inventory, evidence_sha256="e" * 64)
    elif part == "alias_evidence":
        state = replace(state, aliases=(replace(alias(subject), evidence_sha256="e" * 64),))
    elif part == "required":
        subject = replace(
            subject, expected=replace(subject.expected, required_conflict_domains=("domain",))
        )
    elif part == "peer":
        state = replace(state, peers=(claim("peer", paths=()),))
    elif part == "assignment_digest":
        assignment = json.loads(subject.assignment_json)
        assignment["assignment_digest"] = "e" * 64
        subject = repin(subject, assignment=assignment)
    else:
        state = replace(state, roster_complete=False)
    after = inspect(schema, subject=subject, state=state, inventory=inventory)
    assert before.input_fingerprint != after.input_fingerprint


def test_cardinality_caps_at_equality_and_above(schema):
    subject = claim(
        paths=tuple(f"f{i}" for i in range(1000)), domains=tuple(f"d{i}" for i in range(100))
    )
    assert len(inspect(schema, subject=subject).write_claims) == 1000
    with error("schema"):
        inspect(schema, subject=claim(paths=tuple(f"f{i}" for i in range(1001))))
    with error("schema"):
        inspect(schema, subject=claim(domains=tuple(f"d{i}" for i in range(101))))
    peers = tuple(claim(f"peer{i}", paths=()) for i in range(64))
    assert inspect(schema, state=snapshot(peers)).disposition == "compatible"
    with error("bounds"):
        inspect(schema, state=snapshot((*peers, claim("one_more"))))
    aliases = tuple(replace(alias(claim()), environment_id=f"env{i}") for i in range(256))
    assert inspect(schema, state=snapshot(aliases=aliases)).disposition == "compatible"
    with error("bounds"):
        inspect(schema, state=snapshot(aliases=(*aliases, alias(claim()))))


def test_large_inventory_caps_are_real_and_bounded(schema):
    entries = tuple(TreeEntry(f"file{i:06d}", "regular") for i in range(100000))
    assert inspect(schema, inventory=replace(tree(), entries=entries)).disposition == "compatible"
    with error("bounds"):
        inspect(
            schema, inventory=replace(tree(), entries=(*entries, TreeEntry("extra", "regular")))
        )
    changes = tuple(f"new{i:05d}" for i in range(10000))
    result = inspect(schema, change=ChangeInventory(BASE, RESULT, True, H, changes))
    assert len(result.uncovered_paths) == 10000
    with error("bounds"):
        inspect(schema, change=ChangeInventory(BASE, RESULT, True, H, (*changes, "extra")))


def payload(value):
    if type(value) is str:
        return len(value.encode("utf-8"))
    if type(value) is bytes:
        return len(value)
    if type(value) is tuple:
        return sum(payload(item) for item in value)
    if value is None or type(value) is int or type(value) is bool:
        return 0
    return sum(payload(getattr(value, field.name)) for field in fields(value))


def test_total_payload_equality_and_occurrence_charging(schema):
    subject, state, inventory = claim(), snapshot(), tree()
    remaining = 16 * 1024 * 1024 - sum(payload(v) for v in (subject, state, inventory))
    count = math.ceil(remaining / 519)  # 512 path bytes plus seven bytes for "regular".
    lengths = [512] * (count - 1) + [remaining - 519 * (count - 1) - 7]
    if lengths[-1] < 8:
        delta = 8 - lengths[-1]
        lengths[0] -= delta
        lengths[-1] += delta
    entries = tuple(
        TreeEntry(f"f{i:05d}_" + "x" * (length - 7), "regular") for i, length in enumerate(lengths)
    )
    inventory = replace(inventory, entries=entries)
    assert sum(payload(v) for v in (subject, state, inventory)) == 16 * 1024 * 1024
    assert (
        inspect(schema, subject=subject, state=state, inventory=inventory).disposition
        == "compatible"
    )
    with error("bounds"):
        inspect(
            schema,
            subject=subject,
            state=state,
            inventory=replace(inventory, entries=(*entries, TreeEntry("extra", "regular"))),
        )
    shared = b"x" * 1048576
    peer = replace(claim("peer"), assignment_json=shared)
    peers = tuple(
        replace(peer, expected=replace(peer.expected, claim_id=f"peer{i}")) for i in range(16)
    )
    # Must fail in the occurrence budget before the intentionally invalid shared JSON is parsed.
    with error("bounds"):
        inspect(schema, subject=replace(subject, assignment_json=shared), state=snapshot(peers))


def test_outer_bytes_and_paths_are_bounded(schema):
    with error("bounds"):
        inspect(schema, subject=replace(claim(), assignment_json=b"x" * 1048577))
    with error("bounds"):
        inspect(
            schema,
            subject=replace(claim(), expected=replace(claim().expected, binding_json=b"x" * 16385)),
        )
    assert inspect(schema, inventory=tree(("x" * 512,))).disposition == "compatible"
    with error("bounds"):
        inspect(schema, inventory=tree(("x" * 513,)))


def test_cancellation_before_and_during_long_validation(schema, monkeypatch):
    event = Event()
    event.set()
    with pytest.raises(RuntimeError, match="^repository_claims_cancelled$"):
        inspect(schema, event=event, subject=object())
    event.clear()
    original = Event.is_set
    checks = 0

    def observed(instance):
        nonlocal checks
        checks += 1
        if checks == 200:
            instance.set()
        return original(instance)

    monkeypatch.setattr(Event, "is_set", observed)
    inventory = tree(tuple(f"file{i}" for i in range(1000)))
    with pytest.raises(RuntimeError, match="^repository_claims_cancelled$"):
        inspect(schema, event=event, inventory=inventory)
    assert checks == 200
    assert len(inventory.entries) == 1000


def test_fingerprint_matches_explicit_complete_contract_projection(schema):
    subject, state, inventory = claim(), snapshot(), tree()

    def byte_pin(raw):
        return {"sha256": sha256(raw).hexdigest(), "bytes": len(raw)}

    expected = {
        "kind": "repository-claims-exact-file-v1",
        "version": 1,
        "inputs": {
            "schema_sha256": "97569db33cfbc8cefc1d783484de1c188b598aaff3e35c9c26fc9b29b1ac9b6b",
            "subject": {
                "expected": {
                    "claim_id": "subject",
                    "binding_json": byte_pin(subject.expected.binding_json),
                    "assignment_sha256": subject.expected.assignment_sha256,
                    "manifest_sha256": subject.expected.manifest_sha256,
                    "required_conflict_domains": [],
                },
                "assignment_json": byte_pin(subject.assignment_json),
                "manifest_json": byte_pin(subject.manifest_json),
            },
            "snapshot": {
                "scope_owner_id": "owner",
                "revision": 1,
                "tenant_id": "tenant",
                "application_project_id": "project",
                "roster_complete": True,
                "aliases_complete": True,
                "aliases": [],
                "peers": [],
            },
            "base_tree": {
                "tree_id": BASE,
                "complete": True,
                "evidence_sha256": H,
                "entries": [],
            },
            "change": None,
        },
    }
    result = inspect(schema, subject=subject, state=state, inventory=inventory)
    assert result.input_fingerprint == sha256(canonical_json(expected)).hexdigest()


@pytest.mark.parametrize("field", ["assignment_json", "manifest_json", "binding_json"])
def test_original_byte_caps_accept_equality_before_canonical_validation(schema, field):
    subject = claim()
    cap = 16384 if field == "binding_json" else 1048576
    # Valid JSON at the byte cap reaches canonical validation, not the size guard.
    for size, code in ((cap, "canonical"), (cap + 1, "bounds")):
        raw = b" " * (size - 2) + b"{}"
        if field == "binding_json":
            changed = replace(subject, expected=replace(subject.expected, binding_json=raw))
        else:
            changed = replace(subject, **{field: raw})
        with error(code):
            inspect(schema, subject=changed)


def test_node_and_numeric_limits_remain_owned_by_original_json_parser(schema):
    subject = claim()
    for count, code in ((99999, "schema"), (100000, "json")):
        # The array itself is one node. At equality the closed public schema rejects it.
        raw = b"[" + b",".join([b"0"] * count) + b"]"
        with error(code):
            inspect(schema, subject=replace(subject, assignment_json=raw))
    with error("json"):
        inspect(schema, subject=replace(subject, assignment_json=b'{"counter":9007199254740992}'))


@pytest.mark.parametrize("field", ["tenant_id", "application_project_id", "run_id"])
def test_manifest_scope_join_is_not_only_a_byte_hash(schema, field):
    subject = claim()
    manifest = json.loads(subject.manifest_json)
    manifest[field] = "other"
    with error("binding"):
        inspect(schema, subject=repin(subject, manifest=manifest_digest(manifest)))


@pytest.mark.parametrize(
    "field,value",
    [
        ("environment_id", "other"),
        ("connection_id", "other"),
        ("connection_revision", 2),
        ("repository_resource_id", "other"),
        ("repository_resource_revision", 2),
    ],
)
def test_every_alias_key_component_is_required(schema, field, value):
    subject, peer = claim(), claim("peer", ("other_file",))
    changed = replace(alias(subject), **{field: value})
    result = inspect(schema, subject=subject, state=snapshot((peer,), (changed,)))
    assert result.reason_codes == ("alias_unknown",)
    assert result.canonical_repository_id is None


def test_event_flag_cannot_execute_foreign_truthiness(schema):
    called = []

    class ForeignFlag:
        def __bool__(self):
            called.append("bool")
            raise AssertionError("caller truthiness")

    event = Event()
    event._flag = ForeignFlag()
    with error("input"):
        inspect(schema, event=event)
    assert called == []


def original_record_inspection(schema, record, position, object_format):
    """Keep all surrounding evidence valid when testing one original record."""
    inventory = tree(tree_id="b" * (40 if object_format == "sha1" else 64))
    if position == "subject":
        return inspect(schema, subject=record, inventory=inventory)
    return inspect(
        schema,
        subject=claim(object_format=object_format),
        state=snapshot((record,)),
        inventory=inventory,
    )


@pytest.mark.parametrize("object_format", ["sha1", "sha256"])
@pytest.mark.parametrize("position", ["subject", "peer"])
@pytest.mark.parametrize("field", ["assignment_digest", "effective_bundle_digest"])
def test_regression_lf_assignment_digests_are_exact(schema, object_format, position, field):
    record = claim(position, paths=(), object_format=object_format)
    assignment = json.loads(record.assignment_json)
    assignment[field] += "\n"
    record = repin(record, assignment=assignment)
    assert canonical_json(json.loads(record.assignment_json)) == record.assignment_json
    assert sha256(record.assignment_json).hexdigest() == record.expected.assignment_sha256
    with error("schema"):
        original_record_inspection(schema, record, position, object_format)


@pytest.mark.parametrize("object_format", ["sha1", "sha256"])
@pytest.mark.parametrize(
    "position,fields_to_change",
    [
        ("subject", ("base_commit", "expected_base_commit")),
        ("peer", ("base_commit", "expected_base_commit")),
        ("subject", ("target_commit", "expected_target_commit")),
        ("peer", ("target_commit", "expected_target_commit")),
        ("peer", ("base_tree",)),
    ],
)
def test_regression_lf_manifest_objects_are_exact(
    schema, object_format, position, fields_to_change
):
    record = claim(position, paths=(), object_format=object_format)
    manifest = json.loads(record.manifest_json)
    entry = manifest["entries"][0]
    for field in fields_to_change:
        owner = entry["selection"] if field.startswith("expected_") else entry
        owner[field] += "\n"
    manifest = manifest_digest(manifest)
    record = repin(record, manifest=manifest)
    assert canonical_json(json.loads(record.manifest_json)) == record.manifest_json
    assert sha256(record.manifest_json).hexdigest() == record.expected.manifest_sha256
    assert manifest_digest(manifest)["manifest_digest"] == manifest["manifest_digest"]
    with error("schema"):
        original_record_inspection(schema, record, position, object_format)


@pytest.mark.parametrize("object_format", ["sha1", "sha256"])
@pytest.mark.parametrize("position", ["subject", "peer"])
@pytest.mark.parametrize(
    "field",
    ["generation", "objective_revision", "execution_epoch", "project_authorization_revision"],
)
def test_regression_binding_counters_require_exact_safe_int(schema, object_format, position, field):
    bind = binding(case_id="case", generation=1)
    bind[field] = 1e30
    record = claim(position, paths=(), object_format=object_format, bind=bind)
    assert b"1e+30" in record.expected.binding_json
    assert canonical_json(json.loads(record.expected.binding_json)) == record.expected.binding_json
    assert canonical_json(json.loads(record.assignment_json)) == record.assignment_json
    assert sha256(record.assignment_json).hexdigest() == record.expected.assignment_sha256
    with error("schema"):
        original_record_inspection(schema, record, position, object_format)


@pytest.mark.parametrize("owner", ["expected", "assignment"])
@pytest.mark.parametrize(
    "field",
    ["generation", "objective_revision", "execution_epoch", "project_authorization_revision"],
)
def test_each_original_binding_is_typed_before_its_correspondence_join(schema, owner, field):
    bind = binding(case_id="case", generation=1)
    record = claim(paths=(), bind=bind)
    if owner == "expected":
        record = repin(record, expected_binding={**bind, field: 1e30})
    else:
        assignment = json.loads(record.assignment_json)
        assignment["binding"][field] = 1e30
        record = repin(record, assignment=assignment)
    assert canonical_json(json.loads(record.expected.binding_json)) == record.expected.binding_json
    assert canonical_json(json.loads(record.assignment_json)) == record.assignment_json
    assert sha256(record.assignment_json).hexdigest() == record.expected.assignment_sha256
    with error("schema"):
        inspect(schema, subject=record)


@pytest.mark.parametrize("object_format", ["sha1", "sha256"])
@pytest.mark.parametrize("position", ["subject", "peer"])
@pytest.mark.parametrize(
    "bind",
    [
        binding(project_authorization_revision=0),
        binding(case_id="case", generation=1, project_authorization_revision=0),
        binding(
            case_id="case",
            generation=9007199254740991,
            objective_revision=9007199254740991,
            execution_epoch=9007199254740991,
            project_authorization_revision=9007199254740991,
        ),
    ],
)
def test_original_binding_integer_boundaries_remain_valid(schema, object_format, position, bind):
    record = claim(position, paths=(), object_format=object_format, bind=bind)
    result = original_record_inspection(schema, record, position, object_format)
    assert result.disposition == "compatible"
    assert result.reason_codes == ()
    assert result.qualified_for_runtime is False


@pytest.mark.parametrize("object_format", ["sha1", "sha256"])
@pytest.mark.parametrize("position", ["subject", "peer"])
@pytest.mark.parametrize("field", ["expected_base_commit", "expected_target_commit", "base_tree"])
def test_every_original_object_id_has_exact_width_before_joins(
    schema, object_format, position, field
):
    record = claim(position, paths=(), object_format=object_format)
    manifest = json.loads(record.manifest_json)
    entry = manifest["entries"][0]
    owner = entry["selection"] if field.startswith("expected_") else entry
    owner[field] += "\n"
    manifest = manifest_digest(manifest)
    record = repin(record, manifest=manifest)
    assert canonical_json(json.loads(record.manifest_json)) == record.manifest_json
    assert sha256(record.manifest_json).hexdigest() == record.expected.manifest_sha256
    assert manifest_digest(manifest)["manifest_digest"] == manifest["manifest_digest"]
    with error("schema"):
        original_record_inspection(schema, record, position, object_format)
