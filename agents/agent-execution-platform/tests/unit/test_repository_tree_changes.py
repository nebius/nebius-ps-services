"""Offline trees exercise the importer without opening a repository or running Git."""

import hashlib

import pytest

from ai_support.repositories.trees import TreeLimits, check_tree_changes


def oid(kind, data, format="sha1"):
    payload = kind + b" " + str(len(data)).encode("ascii") + b"\0" + data
    return hashlib.new(format, payload, usedforsecurity=False).hexdigest()


def entry(mode, name, digest):
    return mode + b" " + name + b"\0" + bytes.fromhex(digest)


def snapshot(*items, format="sha1"):
    """Include exactly the reachable objects, even when two paths share one ID."""
    tree = b""
    objects = {}
    for mode, name, value in items:
        if mode == b"40000":
            digest, subtree = value
            objects.update(subtree)
        else:
            digest = oid(b"blob", value, format)
            objects[digest] = value
        tree += entry(mode, name, digest)
    digest = oid(b"tree", tree, format)
    objects[digest] = tree
    return digest, objects


FILE = b"100644"
EXEC = b"100755"
DIR = b"40000"
LIMITS = TreeLimits(max_entries=1024, max_bytes=1 << 20)


def compare(before, after, changes, *, format="sha1", claims=None, limits=LIMITS):
    return check_tree_changes(
        object_format=format,
        base_tree=before[0],
        base_objects=before[1],
        proposed_tree=after[0],
        proposed_objects=after[1],
        changed_paths=changes,
        write_claims=changes if claims is None else claims,
        limits=limits,
    )


@pytest.mark.parametrize("format", ["sha1", "sha256"])
def test_exact_changes_include_both_rename_sides_mode_content_and_directory_replacement(format):
    def tree(*args):
        return snapshot(*args, format=format)

    base = tree(
        (FILE, b"a.py", b"old"),
        (DIR, b"a", tree((FILE, b"test", b"same"))),
        (FILE, b"file", b"old"),
        (FILE, b"old", b"before"),
        (FILE, b"tool", b"code"),
    )
    result = tree(
        (FILE, b"a.py", b"new"),
        (DIR, b"a", tree((FILE, b"test", b"same"))),
        (DIR, b"file", tree((FILE, b"x", b"old"))),
        (FILE, b"new", b"before"),
        (EXEC, b"tool", b"code"),
    )
    changes = ["tool", "a.py", "file", "file/x", "new", "old"]
    assert compare(base, result, changes, format=format) == tuple(sorted(changes))
    assert compare(base, base, [], format=format) == ()
    for missing in changes:
        subset = [name for name in changes if name != missing]
        with pytest.raises(ValueError):
            compare(base, result, subset, claims=changes, format=format)
        with pytest.raises(ValueError):
            compare(base, result, changes, claims=subset, format=format)
    with pytest.raises(ValueError):
        compare(base, result, [*changes, "a/test"], format=format)


@pytest.mark.parametrize(
    "name",
    [
        b"",
        b"/",
        b"a/b",
        b".",
        b"..",
        b".git",
        b".GiT.",
        b"x\\y",
        b"%2e",
        b"t\tx",
        b"file\n",
        b"\xff",
        b"a b",
        b"x" * 513,
    ],
)
def test_unsupported_names_rejected_even_on_unchanged_base(name):
    invalid = snapshot((FILE, name, b"unused"))
    with pytest.raises(ValueError, match="^Invalid repository tree$"):
        compare(invalid, invalid, [])


@pytest.mark.parametrize(
    "items",
    [
        [(b"120000", b"link", b"../outside")],
        [(b"160000", b"module", b"target")],
        [(b"0100644", b"x", b"z")],
        [(FILE, b"x", b"a"), (EXEC, b"x", b"b")],
        [(FILE, b"b", b"x"), (FILE, b"a", b"x")],
        [(DIR, b"a", snapshot((FILE, b"x", b"y"))), (FILE, b"a.py", b"x")],
        [(FILE, b"a", b"x"), (FILE, b"a.py", b"x"), (DIR, b"a", snapshot((FILE, b"x", b"y")))],
        [(DIR, b"hidden", snapshot())],
        [(DIR, b"x", snapshot((FILE, b"y" * 511, b"y")))],
    ],
)
def test_unsupported_tree_structure_is_never_normalized(items):
    result = snapshot(*items)
    with pytest.raises(ValueError):
        compare(result, result, [])


@pytest.mark.parametrize(
    "problem", ["missing", "extra", "blob", "tree", "null", "truncated", "mixed"]
)
def test_complete_oid_closure(problem):
    base = snapshot()
    nested = snapshot((FILE, b"file", b"content"))
    tip, objects = snapshot((DIR, b"src", nested))
    raw = objects[tip]
    if problem == "missing":
        del objects[nested[0]]
    elif problem == "extra":
        objects[oid(b"blob", b"unused")] = b"unused"
    elif problem == "blob":
        objects[oid(b"blob", b"content")] = b"tampered"
    elif problem == "tree":
        objects[tip] = b""
    else:
        del objects[tip]
        raw = {"truncated": raw[:-1], "mixed": raw + b"x" * 12, "null": raw[:-20] + bytes(20)}[
            problem
        ]
        tip = oid(b"tree", raw)
        objects[tip] = raw
    with pytest.raises(ValueError):
        compare(base, (tip, objects), ["src/file"])


def test_limits_cover_both_trees_and_each_expansion_of_repeated_objects():
    nested = snapshot((EXEC, b"run", b"content"))
    tip, objects = snapshot((DIR, b"a", nested), (DIR, b"b", nested))
    size = len(objects[tip]) + 2 * sum(map(len, nested[1].values()))
    same = (tip, objects)
    assert compare(same, same, [], limits=TreeLimits(8, 2 * size)) == ()
    for limits in [TreeLimits(7, 2 * size), TreeLimits(8, 2 * size - 1)]:
        with pytest.raises(ValueError):
            compare(same, same, [], limits=limits)


@pytest.mark.parametrize("invalid", [True, False, 0, -1, 1.0, None])
def test_limits_are_positive_integers(invalid):
    for args in [(invalid, 10), (10, invalid)]:
        with pytest.raises(ValueError):
            TreeLimits(*args)


@pytest.mark.parametrize(
    "invalid",
    [
        ["x", "x"],
        ["x", "../outside"],
        ["x", "a//b"],
        ["x", "a/"],
        ["x", "*"],
        ["x", "a\n"],
        ["x", 1],
        "x",
    ],
)
def test_declarations_and_claims_are_literal_unique_paths(invalid):
    result = snapshot((FILE, b"x", b"content"))
    with pytest.raises(ValueError):
        compare(snapshot(), result, invalid)
    with pytest.raises(ValueError):
        compare(snapshot(), result, ["x"], claims=invalid)


def test_claims_must_be_explicit_and_valid_even_for_unchanged_files():
    result = snapshot((DIR, b"src", snapshot((FILE, b"file", b"contents"))))
    for claims in [[], ["src"], ["src/*"], ["src/fil"], ["src/file/another"]]:
        with pytest.raises(ValueError):
            compare(snapshot(), result, ["src/file"], claims=claims)
    assert compare(snapshot(), result, ["src/file"], claims=["src/file", "unused"]) == ("src/file",)


def test_independently_hashed_git_objects_match_snapshot_and_changes():
    # Fixed Git hash-object -t blob/tree --stdin observations for result\n.
    blob = "b2be92b7db01b7bfebb8e0aabd2f546906ff651a"
    nested = "768d3a2182dc6cf6b1aae1957f993b5a96027c00"
    root = "38b8887eb980d13271cf0d0b31ff8347ae898c4d"
    empty = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
    objects = {
        blob: b"result\n",
        nested: b"100755 run\0" + bytes.fromhex(blob),
        root: b"100644 a.py\0" + bytes.fromhex(blob) + b"40000 a\0" + bytes.fromhex(nested),
    }
    assert compare((empty, {empty: b""}), (root, objects), ["a/run", "a.py"]) == ("a.py", "a/run")


@pytest.mark.parametrize("format", ["", "sha512", None, "SHA1", False, []])
def test_no_implicit_object_format(format):
    with pytest.raises(ValueError):
        compare(snapshot(), snapshot(), [], format=format)


@pytest.mark.parametrize(
    "problem",
    [
        "wrong-type",
        "bad-root",
        "stripped",
        "trailing",
        "missing-nul",
        "invalid-key",
        "zero-bytes",
        "empty-child",
    ],
)
def test_reject_malformed_inputs_without_disclosing_names_or_data(problem):
    root, objects = snapshot((EXEC, b"secret", b"secret"))
    raw = objects[root]
    if problem == "wrong-type":
        objects[root] = bytearray(raw)
    elif problem == "bad-root":
        root = root.upper()
    elif problem == "stripped":
        root = root[:-1]
    elif problem == "trailing":
        root += "\n"
    elif problem == "missing-nul":
        del objects[root]
        raw = raw.replace(b"\0", b"x")
        root = oid(b"tree", raw)
        objects[root] = raw
    elif problem == "invalid-key":
        objects[None] = b"secret"
    elif problem == "zero-bytes":
        objects[root] = None
    else:
        root, objects = snapshot((DIR, b"secret", snapshot()))
    with pytest.raises(ValueError, match="^Invalid repository tree$"):
        compare(snapshot(), (root, objects), ["secret"])


def test_path_depth_byte_and_entry_limits_are_inclusive():
    path = "a/" * 255 + "xx"
    tree = snapshot((FILE, b"xx", b"content"))
    for _ in range(255):
        tree = snapshot((DIR, b"a", tree))
    assert len(path) == 512
    assert compare(snapshot(), tree, [path]) == (path,)
    assert compare(snapshot(), snapshot((FILE, b"x" * 512, b"")), ["x" * 512]) == ("x" * 512,)
    with pytest.raises(ValueError):
        compare(snapshot(), tree, [path], limits=TreeLimits(255, 1 << 20))
    with pytest.raises(ValueError):
        compare(snapshot(), tree, [path], limits=None)
    with pytest.raises(ValueError):
        compare(snapshot(), snapshot(), [], claims=[str(i) for i in range(1001)])
    with pytest.raises(ValueError):
        compare(snapshot(), snapshot(), [str(i) for i in range(10_001)])
