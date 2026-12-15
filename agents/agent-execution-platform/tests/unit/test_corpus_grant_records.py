"""Wire grammar controls using independent closed-record fixtures."""

import json
from copy import deepcopy

import pytest

from ai_support.knowledge.corpus_grant_records import CorpusGrantError, _parse_record


def wire(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def record(kind):
    common = dict(
        schema_version=1,
        tenant_id="tenant",
        application_project_id="project",
        source_profile_id="source",
        corpus_id="corpus",
    )
    operation = dict(operation_id="op-1", command_sha256="a" * 64)
    recovery = dict(installation_recovery_generation="installation")
    counters = dict(scope_denial_epoch=1, recorded_seq=1)
    members = dict(importer_principal_ids=["importer"], reader_principal_ids=["reader"])
    provenance = dict(
        source_binding=dict(
            scope_sha256="b" * 64,
            publication_id="publication",
            configuration_generation=1,
            import_sha256="c" * 64,
            application_recovery_generation="application",
        ),
        author_reference=dict(
            actor_user_id="author",
            human_lease_id="d" * 32,
            human_lease_sha256="e" * 64,
            identity_provider_id="idp",
            provider_revision=0,
            principal_authorization_revision=0,
            tenant_authorization_revision=0,
            project_authorization_revision=0,
            application_recovery_generation="application",
            admission_id="admission",
            admission_sha256="f" * 64,
            authorized_at="2024-02-29T00:00:00.000000Z",
            expires_at="2024-03-01T00:00:00.000000Z",
        ),
        recorded_at="2024-02-29T12:00:00.000000Z",
    )
    return {
        "command": {
            **common,
            "operation_id": "op-1",
            "expected_revision": 0,
            "expected_revision_sha256": None,
            "action": "replace",
            **members,
        },
        "metadata": {**common, **operation, **provenance, **recovery, "recorded_seq": 1},
        "revision": {
            **common,
            **operation,
            **provenance,
            **recovery,
            **counters,
            **members,
            "revision": 1,
            "predecessor_sha256": None,
            "state": "enabled",
        },
        "head": {
            **common,
            **recovery,
            **counters,
            "revision": 1,
            "revision_sha256": "a" * 64,
            "state": "enabled",
        },
        "receipt": {
            **common,
            **operation,
            **recovery,
            **counters,
            "revision": 1,
            "revision_sha256": "a" * 64,
            "qualified_for_runtime": False,
        },
    }[kind]


def rejected(content, kind="command", code="corpus_grant_invalid_record"):
    with pytest.raises(CorpusGrantError) as caught:
        _parse_record(content, kind)
    assert caught.value.code == code
    assert caught.value.args == (code,)
    assert caught.value.__suppress_context__


@pytest.mark.parametrize("kind", ["command", "metadata", "revision", "head", "receipt"])
def test_closed_records_and_every_required_member(kind):
    original = record(kind)
    assert _parse_record(wire(original), kind) == original
    for key in original:
        missing = deepcopy(original)
        del missing[key]
        rejected(wire(missing), kind)
    rejected(wire({**original, "unknown": "private-value"}), kind)


@pytest.mark.parametrize(
    "content",
    [
        None,
        "{}",
        bytearray(b"{}"),
        memoryview(b"{}"),
        b"",
        b"\xff",
        b"null",
        b"[]",
        b"true",
        b"NaN",
        b"Infinity",
        b"{",
        b'{"x":1,"x":2}',
        b'{"x":"\\ud800"}',
    ],
)
def test_invalid_envelopes_and_json(content):
    rejected(content)


def test_bytes_subclass_is_not_an_envelope():
    class Derived(bytes):
        pass

    rejected(Derived(wire(record("command"))))


@pytest.mark.parametrize(
    "content,code", [(b" " * 65536, "invalid_record"), (b" " * 65537, "record_too_large")]
)
def test_size_boundary(content, code):
    rejected(content, code="corpus_grant_" + code)


@pytest.mark.parametrize("size", [65535, 65536])
def test_valid_record_at_byte_limit(size):
    original = record("command")
    for key in ("importer_principal_ids", "reader_principal_ids"):
        original[key] = [f"{index:02}" + "x" * 510 for index in range(64)]
    excess = len(wire(original)) - size
    assert excess > 0
    for key in ("reader_principal_ids", "importer_principal_ids"):
        for index in range(63, -1, -1):
            remove = min(excess, 510)
            if remove:
                original[key][index] = original[key][index][:-remove]
                excess -= remove
    assert excess == 0 and len(wire(original)) == size
    assert _parse_record(wire(original), "command") == original


@pytest.mark.parametrize("kind", ["command", "metadata", "revision", "head", "receipt"])
@pytest.mark.parametrize("version", [True, False, 0, 2, "1", None])
def test_all_versions_are_exact_one(kind, version):
    rejected(wire({**record(kind), "schema_version": version}), kind)


@pytest.mark.parametrize(
    "part,key",
    [
        ("source_binding", "configuration_generation"),
        ("author_reference", "provider_revision"),
        ("author_reference", "principal_authorization_revision"),
        ("author_reference", "tenant_authorization_revision"),
        ("author_reference", "project_authorization_revision"),
    ],
)
@pytest.mark.parametrize("value", [True, False, -1, 2**53, "0", None])
def test_nested_numeric_types_are_strict(part, key, value):
    original = record("metadata")
    original[part][key] = value
    rejected(wire(original), "metadata")


@pytest.mark.parametrize(
    "part,key",
    [
        ("source_binding", "scope_sha256"),
        ("source_binding", "import_sha256"),
        ("author_reference", "human_lease_sha256"),
        ("author_reference", "admission_sha256"),
    ],
)
def test_nested_digests_have_exact_grammar(part, key):
    original = record("metadata")
    original[part][key] = "A" * 64
    rejected(wire(original), "metadata")


def test_noncanonical_equivalent_json():
    original = wire(record("command"))
    for value in (
        original + b"\n",
        b" " + original,
        original.replace(b'"tenant"', b'"\\u0074enant"'),
        original.replace(b'"schema_version":1', b'"schema_version":1.0'),
        json.dumps(record("command")).encode(),
        original.replace(b'"expected_revision":0', b'"expected_revision":-0'),
    ):
        rejected(value)


@pytest.mark.parametrize(
    "extra",
    [
        [0] * 1025,
        [[[[[[[[[0]]]]]]]]],
        {"x": {"x": {"x": {"x": {"x": {"x": {"x": {"x": {"x": 0}}}}}}}}},
    ],
)
def test_structural_limits(extra):
    rejected(wire({**record("command"), "extra": extra}))


@pytest.mark.parametrize("value", ["", "x" * 513, "a\x00b", 0, True, [], None])
def test_text_rejects_invalid_scalars(value):
    for key in ("tenant_id", "application_project_id", "source_profile_id", "corpus_id"):
        rejected(wire({**record("command"), key: value}))


@pytest.mark.parametrize("value", ["x", "é" * 512, "😀" * 512])
def test_text_counts_unicode_characters(value):
    original = {**record("command"), "tenant_id": value}
    assert _parse_record(wire(original), "command") == original


@pytest.mark.parametrize("value", ["", "_first", "a/b", "a b", "é", "a" * 129, True, 1])
def test_control_id_rejections(value):
    rejected(wire({**record("command"), "operation_id": value}))


@pytest.mark.parametrize("value", ["a", "A0_.:-", "a" * 128])
def test_control_id_boundary(value):
    original = {**record("command"), "operation_id": value}
    assert _parse_record(wire(original), "command") == original


@pytest.mark.parametrize("value", [True, False, -1, 2**53, 1.5, "1", None])
def test_natural_is_an_exact_bounded_integer(value):
    rejected(
        wire(
            {**record("command"), "expected_revision": value, "expected_revision_sha256": "a" * 64}
        )
    )


@pytest.mark.parametrize("field", ["revision", "scope_denial_epoch", "recorded_seq"])
@pytest.mark.parametrize("value", [0, -1, True, False, 2**53, "1"])
def test_positive_is_an_exact_bounded_integer(field, value):
    rejected(wire({**record("head"), field: value}), "head")


def test_maximum_counters_and_zero_human_revisions():
    command = {
        **record("command"),
        "expected_revision": 2**53 - 1,
        "expected_revision_sha256": "a" * 64,
    }
    assert _parse_record(wire(command), "command") == command
    metadata = record("metadata")
    assert _parse_record(wire(metadata), "metadata") == metadata
    for key in (
        "provider_revision",
        "principal_authorization_revision",
        "tenant_authorization_revision",
        "project_authorization_revision",
    ):
        metadata["author_reference"][key] = 2**53 - 1
    assert _parse_record(wire(metadata), "metadata") == metadata


@pytest.mark.parametrize(
    "value", ["A" * 64, "g" * 64, "a" * 63, "a" * 65, "a" * 64 + "\n", 0, None]
)
def test_digest_rejections(value):
    rejected(wire({**record("head"), "revision_sha256": value}), "head")


@pytest.mark.parametrize(
    "value", ["A" * 32, "g" * 32, "a" * 31, "a" * 33, "a" * 32 + "\n", 0, None]
)
def test_lease_id_rejections(value):
    original = record("metadata")
    original["author_reference"]["human_lease_id"] = value
    rejected(wire(original), "metadata")


@pytest.mark.parametrize(
    "value",
    [
        "2023-02-29T00:00:00.000000Z",
        "0000-01-01T00:00:00.000000Z",
        "2024-04-31T00:00:00.000000Z",
        "2024-13-01T00:00:00.000000Z",
        "2024-01-00T00:00:00.000000Z",
        "2024-01-01T24:00:00.000000Z",
        "2024-01-01T00:60:00.000000Z",
        "2024-01-01T00:00:60.000000Z",
        "2024-01-01T00:00:00.00000Z",
        "2024-01-01T00:00:00.000000+00:00",
        "２０２４-01-01T00:00:00.000000Z",
        None,
    ],
)
def test_instant_exact_calendar_grammar(value):
    original = record("metadata")
    for location, key in (
        (original, "recorded_at"),
        (original["author_reference"], "authorized_at"),
        (original["author_reference"], "expires_at"),
    ):
        before = location[key]
        location[key] = value
        rejected(wire(original), "metadata")
        location[key] = before


@pytest.mark.parametrize("size", [0, 64])
def test_independent_principal_lists_and_boundary(size):
    original = record("command")
    original["importer_principal_ids"] = [f"p{i:02}" for i in range(size)]
    original["reader_principal_ids"] = list(original["importer_principal_ids"])
    assert _parse_record(wire(original), "command") == original
    original["reader_principal_ids"] = []
    assert _parse_record(wire(original), "command") == original


@pytest.mark.parametrize(
    "principals",
    [
        [f"p{i:02}" for i in range(65)],
        ["a", "a"],
        ["b", "a"],
        [""],
        ["x" * 513],
        [False],
        "a",
        None,
    ],
)
def test_principal_rejections(principals):
    for key in ("importer_principal_ids", "reader_principal_ids"):
        rejected(wire({**record("command"), key: principals}))


def test_unicode_codepoint_order_and_no_normalization():
    original = record("command")
    original["reader_principal_ids"] = ["e\u0301", "é", "\ue000", "😀"]
    assert _parse_record(wire(original), "command") == original


@pytest.mark.parametrize("kind", ["command", "revision"])
def test_predecessor_and_denial_constraints(kind):
    original = record(kind)
    number, digest = (
        ("expected_revision", "expected_revision_sha256")
        if kind == "command"
        else ("revision", "predecessor_sha256")
    )
    rejected(wire({**original, digest: "a" * 64}), kind)
    rejected(wire({**original, number: 2}), kind)
    action = "action" if kind == "command" else "state"
    original[action] = "deny" if kind == "command" else "denied"
    rejected(wire(original), kind)
    original["importer_principal_ids"] = []
    rejected(wire(original), kind)
    original["reader_principal_ids"] = []
    assert _parse_record(wire(original), kind) == original


@pytest.mark.parametrize("part", ["source_binding", "author_reference"])
def test_nested_objects_are_closed(part):
    original = record("metadata")
    for key in original[part]:
        missing = deepcopy(original)
        del missing[part][key]
        rejected(wire(missing), "metadata")
    original[part]["extra"] = "private"
    rejected(wire(original), "metadata")


@pytest.mark.parametrize("value", [0, None, True, "false"])
def test_receipt_qualification_is_literal_false(value):
    rejected(wire({**record("receipt"), "qualified_for_runtime": value}), "receipt")
