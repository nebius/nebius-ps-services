"""Real ZIP records and hostile byte variants for the upload-only structure profile."""

from __future__ import annotations

import copy
import hashlib
import io
import json
import stat
import struct
import traceback
import uuid
import zipfile
import zlib
from dataclasses import FrozenInstanceError, asdict

import pytest

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.extensions.package_validation import inspect_upload_package

MIB = 1024**2
METADATA = {
    "owner": "unverified uploader",
    "source_commit": None,
    "license": "unverified-license",
    "provenance_ref": "unverified-provenance",
    "compatibility_evidence_ids": ["unverified"],
    "evaluation_evidence_ids": ["unverified"],
    "revocation_key": "example-placeholder",
}
FILES = {
    "alpha/SKILL.md": b"# Alpha\r\nInstructions.\n",
    "alpha/notes.txt": "Notes: caf\u00e9\n".encode(),
    "beta/SKILL.md": b"# Beta\n",
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def archive(files=None, method=zipfile.ZIP_DEFLATED, *, mode=stat.S_IFREG | 0o644):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=method, allowZip64=False) as writer:
        for path, data in (FILES if files is None else files).items():
            info = zipfile.ZipInfo(path, (2026, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = mode << 16
            info.compress_type = method
            writer.writestr(info, data)
    return output.getvalue()


def skill(identity, paths, files, carrier, *, dependencies=()):
    return {
        "skill_id": identity,
        "version": "independent-component-version",
        "metadata": copy.deepcopy(METADATA),
        "artifact_id": "upload-artifact",
        "artifact_digest": digest(carrier),
        "entrypoint": next(path for path in paths if path.endswith("SKILL.md")),
        "files": [{"path": path, "sha256": digest(files[path])} for path in paths],
        "depends_on_skill_ids": list(dependencies),
        "required_tool_profile_ids": [],
        "allow_implicit_invocation": False,
        "content_kind": "instruction_only",
    }


def manifest(carrier, files=None):
    files = FILES if files is None else files
    return {
        "schema_version": 1,
        "namespace": "project/example",
        "name": "upload",
        "version": "independent-package-version",
        "source": {
            "kind": "upload",
            "reference": "upload-artifact",
            "digest": digest(carrier),
            "commit": None,
        },
        "artifact_digest": digest(carrier),
        "provenance_artifact_id": "unverified-provenance",
        "dependency_inventory_artifact_id": "unverified-inventory",
        "components": [skill("all", list(files), files, carrier)],
    }


def inspect(carrier, value=None, files=None):
    return inspect_upload_package(canonical_json(value or manifest(carrier, files)), carrier)


def positions(carrier):
    end = len(carrier) - 22
    central = struct.unpack_from("<I", carrier, end + 16)[0]
    local = struct.unpack_from("<I", carrier, central + 42)[0]
    return local, central, end


def changed(carrier, offset, fmt, value):
    result = bytearray(carrier)
    struct.pack_into(fmt, result, offset, value)
    return bytes(result)


def same_headers(carrier, local_offset, central_offset, fmt, value):
    local, central, _ = positions(carrier)
    return changed(
        changed(carrier, local + local_offset, fmt, value), central + central_offset, fmt, value
    )


def raw_single(name=b"SKILL.md", data=b"Text\n", *, compressed=None, size=None, crc=None):
    """Independent records allow malformed streams without a writer correcting them."""
    if compressed is None:
        encoder = zlib.compressobj(wbits=-15)
        compressed = encoder.compress(data) + encoder.flush()
    size = len(data) if size is None else size
    crc = zlib.crc32(data) if crc is None else crc
    local = (
        struct.pack(
            "<4s5H3I2H", b"PK\x03\x04", 20, 0, 8, 0, 0, crc, len(compressed), size, len(name), 0
        )
        + name
        + compressed
    )
    central = (
        struct.pack(
            "<4s6H3I5H2I",
            b"PK\x01\x02",
            0x314,
            20,
            0,
            8,
            0,
            0,
            crc,
            len(compressed),
            size,
            len(name),
            0,
            0,
            0,
            0,
            (stat.S_IFREG | 0o644) << 16,
            0,
        )
        + name
    )
    end = struct.pack("<4s4H2IH", b"PK\x05\x06", 0, 0, 1, 1, len(central), len(local), 0)
    return local + central + end


@pytest.mark.parametrize("method", [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED])
def test_two_skills_exact_bytes_independent_labels_and_immutable_result(method):
    carrier = archive(method=method)
    value = manifest(carrier)
    value["components"] = [
        skill("beta", ["beta/SKILL.md"], FILES, carrier, dependencies=["alpha"]),
        skill("alpha", ["alpha/SKILL.md", "alpha/notes.txt"], FILES, carrier),
    ]
    original = copy.deepcopy(value)
    encoded = json.dumps(value, indent=2).encode()
    saved = (encoded, carrier)
    result = inspect_upload_package(encoded, carrier)
    assert result.manifest_digest == digest(canonical_json(value))
    assert result.carrier_digest == digest(carrier)
    assert result.manifest_json == canonical_json(original)
    assert result.skill_order == ("alpha", "beta")
    assert [(item.path, item.sha256, item.size) for item in result.files] == [
        (path, digest(data), len(data)) for path, data in sorted(FILES.items())
    ]
    assert result.scope == "instruction-only-upload-structure"
    assert result.qualified_for_runtime is False
    assert (encoded, carrier) == saved and value == original
    with pytest.raises(FrozenInstanceError):
        result.qualified_for_runtime = True
    with pytest.raises(FrozenInstanceError):
        result.files[0].size = 1


def test_credential_example_does_not_produce_a_secret_safety_claim():
    files = {"SKILL.md": b"# Example only\npassword: <REDACTED-EXAMPLE>\n"}
    result = inspect(archive(files), files=files)
    assert result.qualified_for_runtime is False
    assert set(asdict(result)) == {
        "manifest_digest",
        "carrier_digest",
        "manifest_json",
        "files",
        "skill_order",
        "scope",
        "qualified_for_runtime",
    }


@pytest.mark.parametrize("method", [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED])
@pytest.mark.parametrize("kind", ["assignment", "private_key"])
def test_embedded_secret_content_rejected(method, kind):
    marker = uuid.uuid4().hex
    text = "api_key=" + marker if kind == "assignment" else "-----BEGIN " + "PRIVATE KEY-----"
    files = {"SKILL.md": ("# Instructions\n" + text + "\n").encode()}
    carrier = archive(files, method)
    with pytest.raises(ValueError, match="^extension_secret$") as error:
        inspect(carrier, files=files)
    assert marker not in str(error.value)
    assert text not in str(error.value)


@pytest.mark.parametrize(
    "field",
    ["owner", "license", "provenance_ref", "compatibility_evidence_ids", "evaluation_evidence_ids"],
)
@pytest.mark.parametrize("kind", ["assignment", "private_key"])
def test_embedded_secret_metadata_rejected(field, kind):
    marker = uuid.uuid4().hex
    text = (
        'password="' + marker + '"'
        if kind == "assignment"
        else "-----BEGIN RSA " + "PRIVATE KEY-----"
    )
    carrier = archive()
    value = manifest(carrier)
    value["components"][0]["metadata"][field] = [text] if field.endswith("_ids") else text
    ContractRegistry().validate("ExtensionPackage", value)
    with pytest.raises(ValueError, match="^extension_secret$") as error:
        inspect(carrier, value)
    assert marker not in str(error.value)
    assert text not in str(error.value)


@pytest.mark.parametrize("method", [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED])
@pytest.mark.parametrize(
    "reference",
    [
        "<provided>",
        "${BOUND_VALUE}",
        "secret:bound",
        "secret://bound",
        "null",
        "None",
        "PLACEHOLDER",
    ],
)
def test_secret_reference_and_placeholder_exceptions_preserved(method, reference):
    text = 'password="' + reference + '"'
    files = {"SKILL.md": text.encode()}
    carrier = archive(files, method)
    value = manifest(carrier, files)
    value["components"][0]["metadata"]["owner"] = text
    result = inspect(carrier, value)
    assert result.manifest_json == canonical_json(value)
    assert result.files[0].sha256 == digest(files["SKILL.md"])
    assert result.qualified_for_runtime is False


def test_escaped_json_metadata_is_scanned_after_decoding():
    marker = uuid.uuid4().hex
    carrier = archive()
    value = manifest(carrier)
    value["version"] = "token=" + marker
    encoded = canonical_json(value).replace(b"token=", b"\\u0074oken=")
    with pytest.raises(ValueError, match="^extension_secret$"):
        inspect_upload_package(encoded, carrier)


def test_secret_at_bounded_text_tail_is_not_skipped():
    tail = ("\ntoken=" + uuid.uuid4().hex).encode()
    files = {"SKILL.md": b"x" * (MIB - len(tail)) + tail}
    with pytest.raises(ValueError, match="^extension_secret$"):
        inspect(archive(files), files=files)


@pytest.mark.parametrize(
    "field", ["artifact_digest", "source", "component_digest", "artifact_id", "source_commit"]
)
def test_carrier_identity_joins(field):
    carrier = archive()
    value = manifest(carrier)
    if field == "artifact_digest":
        value[field] = "0" * 64
    elif field == "source":
        value[field]["digest"] = "0" * 64
    elif field == "component_digest":
        value["components"][0]["artifact_digest"] = "0" * 64
    elif field == "artifact_id":
        value["components"][0][field] = "another-artifact"
    else:
        value["components"][0]["metadata"][field] = "0" * 40
    ContractRegistry().validate("ExtensionPackage", value)
    with pytest.raises(ValueError, match="extension_(carrier_digest|component_identity)$"):
        inspect(carrier, value)


@pytest.mark.parametrize(
    "kind,commit", [("catalog", None), ("repository", "a" * 40), ("mcp_endpoint", None)]
)
def test_only_upload_source(kind, commit):
    carrier = archive()
    value = manifest(carrier)
    value["source"].update(kind=kind, commit=commit)
    ContractRegistry().validate("ExtensionPackage", value)
    with pytest.raises(ValueError, match="extension_source$"):
        inspect(carrier, value)


@pytest.mark.parametrize("case", ["tool", "executable", "profile"])
def test_no_external_execution_requirements(case):
    carrier = archive()
    value = manifest(carrier)
    component = value["components"][0]
    if case == "tool":
        component["required_tool_profile_ids"] = ["external-tool"]
    else:
        component["execution_profile_id"] = "external-profile"
        if case == "executable":
            component["content_kind"] = "executable"
    with pytest.raises(ValueError, match="extension_(execution_unsupported|manifest)$"):
        inspect(carrier, value)


@pytest.mark.parametrize("kind", ["mcp", "hook"])
def test_other_valid_component_types_rejected_not_dropped(kind):
    carrier = archive()
    value = manifest(carrier)
    if kind == "mcp":
        component = {
            "server_id": "server",
            "version": "1",
            "metadata": METADATA,
            "deployment": "hosted_http",
            "transport": "streamable_http",
            "protocol_revision": "declared",
            "auth_profiles": ["none"],
            "configuration_schema_artifact_id": "schema",
            "configuration_schema_digest": "0" * 64,
            "adapter_id": "adapter",
            "capabilities": ["tools"],
            "hosted_qualification_id": "claim",
        }
    else:
        component = {
            "schema_version": 1,
            "hook_id": "hook",
            "events": ["before-tool"],
            "mode": "observational",
            "entrypoint": "SKILL.md",
            "dependency_bundle_digest": "0" * 64,
            "timeout_ms": 1,
            "max_output_bytes": 1,
            "max_retries": 0,
            "max_recursion_depth": 0,
            "eligible_role_ids": ["role"],
            "input_schema_digest": "0" * 64,
            "network_policy": "mediated-only",
            "external_effects": "domain-owner-only",
            "retry_policy": "reconcile-before-retry",
        }
    value["components"].append(component)
    ContractRegistry().validate("ExtensionPackage", value)
    with pytest.raises(ValueError, match="extension_component$"):
        inspect(carrier, value)


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "extra",
        "duplicate",
        "overlap",
        "entrypoint",
        "entrypoint_case",
        "duplicate_id",
        "hash",
    ],
)
def test_complete_disjoint_inventory_and_entrypoints(case):
    carrier = archive()
    value = manifest(carrier)
    component = value["components"][0]
    if case == "missing":
        component["files"].pop()
    elif case == "extra":
        component["files"].append({"path": "extra.txt", "sha256": "0" * 64})
    elif case == "duplicate":
        component["files"].append({"path": "alpha/SKILL.md", "sha256": "0" * 64})
    elif case in {"overlap", "duplicate_id"}:
        other = copy.deepcopy(component)
        other["skill_id"] = "other" if case == "overlap" else component["skill_id"]
        value["components"].append(other)
    elif case == "entrypoint":
        component["entrypoint"] = "missing/SKILL.md"
    elif case == "entrypoint_case":
        component["entrypoint"] = "alpha/notes.txt"
    else:
        component["files"][0]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="extension_"):
        inspect(carrier, value)


def test_dependency_order_is_lexical_among_currently_ready_nodes():
    files = {name + "/SKILL.md": b"text" for name in ("z", "b", "a", "c")}
    carrier = archive(files)
    value = manifest(carrier, files)
    value["components"] = [
        skill(name, [name + "/SKILL.md"], files, carrier, dependencies=["a"] if name == "b" else [])
        for name in ("z", "b", "c", "a")
    ]
    assert inspect(carrier, value).skill_order == ("a", "b", "c", "z")


@pytest.mark.parametrize("case", ["missing", "self", "cycle"])
def test_bad_dependencies(case):
    files = {"a/SKILL.md": b"a", "b/SKILL.md": b"b"}
    carrier = archive(files)
    value = manifest(carrier, files)
    value["components"] = [
        skill("a", ["a/SKILL.md"], files, carrier),
        skill("b", ["b/SKILL.md"], files, carrier),
    ]
    value["components"][0]["depends_on_skill_ids"] = [
        "missing" if case == "missing" else "a" if case == "self" else "b"
    ]
    if case == "cycle":
        value["components"][1]["depends_on_skill_ids"] = ["a"]
    with pytest.raises(ValueError, match="extension_dependency"):
        inspect(carrier, value)


@pytest.mark.parametrize(
    "path",
    [
        "/SKILL.md",
        "./SKILL.md",
        "a/../SKILL.md",
        "a//SKILL.md",
        "a\\SKILL.md",
        "a%2fSKILL.md",
        "SKILL.md/",
        "a/./SKILL.md",
        "SKILL.MD",
        "file.py",
        "SKILL.md\x00.txt",
        "\u00e9/SKILL.md",
        "a/" * 16 + "SKILL.md",
        "a" * 505 + "/SKILL.md",
    ],
)
def test_zip_path_smuggling(path):
    carrier = raw_single(name=path.encode("utf-8"))
    with pytest.raises(ValueError, match="extension_(path|zip_layout)$"):
        inspect(carrier, manifest(carrier, {"SKILL.md": b"Text\n"}))


@pytest.mark.parametrize(
    "paths",
    [
        ("a/SKILL.md", "a/skill.md"),
        ("a/SKILL.md", "A/SKILL.md"),
        ("a.md", "a.md/SKILL.md"),
        ("a.md", "A.md/SKILL.md"),
    ],
)
def test_casefold_aliases_and_file_parent_collision(paths):
    files = dict.fromkeys(paths, b"Text")
    with pytest.raises(ValueError, match="extension_file_alias$"):
        inspect(archive(files), files=files)


@pytest.mark.parametrize(
    "mode",
    [
        stat.S_IFLNK | 0o644,
        stat.S_IFDIR | 0o644,
        stat.S_IFCHR | 0o644,
        stat.S_IFBLK | 0o644,
        stat.S_IFIFO | 0o644,
        stat.S_IFSOCK | 0o644,
        stat.S_IFREG | 0o755,
        stat.S_IFREG | 0o4644,
        stat.S_IFREG | 0o2644,
        stat.S_IFREG | 0o1644,
    ],
)
def test_unsafe_modes_and_types(mode):
    with pytest.raises(ValueError, match="extension_file_mode$"):
        inspect(archive(mode=mode))


@pytest.mark.parametrize("mode", [0o600, stat.S_IFREG | 0o444, stat.S_IFREG | 0o664])
def test_regular_nonexecutable_modes(mode):
    assert inspect(archive(mode=mode)).qualified_for_runtime is False


@pytest.mark.parametrize("case", ["directory", "volume", "unknown_dos", "unknown_host", "dos_unix"])
def test_external_attribute_ambiguities(case):
    carrier = archive()
    _, central, _ = positions(carrier)
    if case in {"unknown_host", "dos_unix"}:
        carrier = changed(carrier, central + 4, "<H", 0xA14 if case == "unknown_host" else 20)
    else:
        external = struct.unpack_from("<I", carrier, central + 38)[0]
        carrier = changed(
            carrier,
            central + 38,
            "<I",
            external | {"directory": 0x10, "volume": 8, "unknown_dos": 0x40}[case],
        )
    with pytest.raises(ValueError, match="extension_(file_mode|zip_profile)$"):
        inspect(carrier)


@pytest.mark.parametrize("flag", [1, 8, 16, 32, 64, 128, 256, 512, 1024, 4096, 8192, 16384, 32768])
def test_unsupported_flags_including_encryption_and_descriptors(flag):
    carrier = same_headers(archive(), 6, 8, "<H", flag)
    with pytest.raises(ValueError, match="extension_zip_profile$"):
        inspect(carrier)


@pytest.mark.parametrize("flags", [0, 2, 4, 6, 0x800, 0x806])
def test_supported_deflate_options_and_utf8_flag(flags):
    assert inspect(same_headers(archive(), 6, 8, "<H", flags)).qualified_for_runtime is False


@pytest.mark.parametrize(
    "local_field,central_field,fmt,value",
    [
        (4, 6, "<H", 45),
        (8, 10, "<H", 12),
        (28, 30, "<H", 1),
        (18, 20, "<I", 0xFFFFFFFF),
        (22, 24, "<I", 0xFFFFFFFF),
    ],
)
def test_unsupported_zip_profiles(local_field, central_field, fmt, value):
    carrier = same_headers(archive(), local_field, central_field, fmt, value)
    with pytest.raises(ValueError, match="extension_"):
        inspect(carrier)


@pytest.mark.parametrize(
    "field,fmt,value",
    [
        (4, "<H", 10),
        (6, "<H", 0x800),
        (8, "<H", 0),
        (10, "<H", 1),
        (12, "<H", 1),
        (14, "<I", 0),
        (18, "<I", 1),
        (22, "<I", 1),
        (26, "<H", 1),
        (28, "<H", 1),
        (30, "<B", ord("x")),
    ],
)
def test_local_central_disagreement(field, fmt, value):
    carrier = archive()
    local, _, _ = positions(carrier)
    with pytest.raises(ValueError, match="extension_zip_local_identity$"):
        inspect(changed(carrier, local + field, fmt, value))


@pytest.mark.parametrize(
    "case",
    [
        "prepend",
        "append",
        "truncate",
        "extra_end",
        "central_comment",
        "archive_comment",
        "split_disk",
        "entry_disk",
        "count",
        "offset",
        "overlap",
        "central_size",
        "hidden_central",
        "local_gap",
    ],
)
def test_complete_record_coverage(case):
    carrier = archive()
    local, central, end = positions(carrier)
    if case == "prepend":
        carrier = b"hidden" + carrier
    elif case == "append":
        carrier += b"hidden"
    elif case == "truncate":
        carrier = carrier[:-1]
    elif case == "extra_end":
        carrier += carrier[-22:]
    elif case == "central_comment":
        carrier = changed(carrier, central + 32, "<H", 1)
    elif case == "archive_comment":
        carrier = changed(carrier, end + 20, "<H", 1)
    elif case == "split_disk":
        carrier = changed(carrier, end + 4, "<H", 1)
    elif case == "entry_disk":
        carrier = changed(carrier, central + 34, "<H", 1)
    elif case == "count":
        carrier = changed(carrier, end + 10, "<H", 0xFFFF)
    elif case == "offset":
        carrier = changed(carrier, central + 42, "<I", 0xFFFFFFFF)
    elif case == "overlap":
        carrier = changed(carrier, central + 46 + len("alpha/SKILL.md") + 42, "<I", local)
    elif case == "central_size":
        carrier = changed(carrier, end + 12, "<I", 1)
    elif case == "hidden_central":
        carrier = changed(changed(carrier, end + 8, "<H", 1), end + 10, "<H", 1)
    else:
        # Repair downstream offsets so only complete local coverage rejects this gap.
        carrier = b"x" + carrier
        cursor = central + 1
        while carrier[cursor : cursor + 4] == b"PK\x01\x02":
            previous = struct.unpack_from("<I", carrier, cursor + 42)[0]
            carrier = changed(carrier, cursor + 42, "<I", previous + 1)
            cursor += 46 + struct.unpack_from("<H", carrier, cursor + 28)[0]
        carrier = changed(carrier, end + 1 + 16, "<I", central + 1)
    with pytest.raises(ValueError, match="extension_"):
        inspect(carrier)


@pytest.mark.parametrize(
    "case",
    [
        "truncated",
        "junk",
        "second_stream",
        "invalid",
        "size_low",
        "size_high",
        "crc",
        "actual_file_limit",
    ],
)
def test_full_compressed_stream_and_actual_output(case):
    data = b"Text\n" * 100
    encoder = zlib.compressobj(wbits=-15)
    compressed = encoder.compress(data) + encoder.flush()
    kwargs = {}
    if case == "truncated":
        compressed = compressed[:-1]
    elif case == "junk":
        compressed += b"hidden"
    elif case == "second_stream":
        compressed += compressed
    elif case == "invalid":
        compressed = b"\xff" * 8
    elif case in {"size_low", "size_high"}:
        kwargs["size"] = len(data) - 1 if case == "size_low" else len(data) + 1
    elif case == "crc":
        kwargs["crc"] = 0
    else:
        data = b"a" * (MIB + 1)
        encoder = zlib.compressobj(wbits=-15)
        compressed = encoder.compress(data) + encoder.flush()
        kwargs["size"] = 1
    carrier = raw_single(data=data, compressed=compressed, **kwargs)
    with pytest.raises(
        ValueError, match="extension_(compressed_stream|file_size|file_crc|expanded_limit)$"
    ):
        inspect(carrier, files={"SKILL.md": data})


def test_high_level_reader_counterexample_does_not_hide_extra_deflate_output():
    carrier = raw_single(data=b"abcdef", size=3, crc=zlib.crc32(b"abc"))
    with zipfile.ZipFile(io.BytesIO(carrier)) as reader:
        assert reader.read("SKILL.md") == b"abc"
    with pytest.raises(ValueError, match="extension_file_size$"):
        inspect(carrier, files={"SKILL.md": b"abc"})


@pytest.mark.parametrize(
    "data",
    [
        b"\xff",
        b"a\x00b",
        b"a\x1fb",
        b"a\x7fb",
        "a\u0085b".encode(),
        b"#!python\n",
        "\ufeff#!sh\n".encode(),
    ],
)
def test_nontext_controls_and_shebangs(data):
    files = {"SKILL.md": data}
    with pytest.raises(ValueError, match="extension_text$"):
        inspect(archive(files), files=files)


def test_text_retains_utf8_newlines_tabs_and_no_normalization():
    files = {"SKILL.md": "\t# Caf\u00e9\r\nCafe\u0301\n\U0001f600".encode()}
    assert inspect(archive(files), files=files).files[0].sha256 == digest(files["SKILL.md"])


def test_exact_file_and_expanded_limits_and_overflow():
    files = {"SKILL.md": b"x" * MIB} | {f"{n}.txt": b"x" * MIB for n in range(15)}
    assert sum(item.size for item in inspect(archive(files), files=files).files) == 16 * MIB
    files["overflow.txt"] = b"x"
    with pytest.raises(ValueError, match="extension_expanded_limit$"):
        inspect(archive(files), files=files)
    files = {"SKILL.md": b"x" * (MIB + 1)}
    with pytest.raises(ValueError, match="extension_file_limit$"):
        inspect(archive(files), files=files)


def test_forged_output_cannot_contribute_unadvertised_bytes_to_total():
    carrier = raw_single(data=b"x" * MIB, size=0, crc=zlib.crc32(b""))
    with pytest.raises(ValueError, match="extension_file_size$"):
        inspect(carrier, files={"SKILL.md": b""})


def test_file_count_bound_and_path_depth_boundary():
    root = "a/" * 15 + "SKILL.md"
    files = {root: b""} | {f"{n}.txt": b"" for n in range(499)}
    assert len(inspect(archive(files), files=files).files) == 500
    files["overflow.txt"] = b""
    carrier = archive(files)
    with pytest.raises(ValueError, match="extension_zip_layout$"):
        inspect(carrier, manifest(carrier))


def test_total_file_declarations_bound_across_components():
    files = {"a/SKILL.md": b"a", "b/SKILL.md": b"b"} | {f"{n}.txt": b"" for n in range(499)}
    carrier = archive({"SKILL.md": b""})
    value = manifest(carrier)
    paths = list(files)
    value["components"] = [
        skill("a", [paths[0], *paths[2:252]], files, carrier),
        skill("b", [paths[1], *paths[252:]], files, carrier),
    ]
    ContractRegistry().validate("ExtensionPackage", value)
    with pytest.raises(ValueError, match="extension_file_limit$"):
        inspect(carrier, value)


@pytest.mark.parametrize(
    "case",
    [
        "manifest",
        "zip",
        "mutable_manifest",
        "mutable_zip",
        "duplicate_json",
        "invalid_json",
        "nonfinite",
        "deep",
        "float_version",
    ],
)
def test_inputs_and_json_limits(case):
    carrier = archive()
    encoded = canonical_json(manifest(carrier))
    if case == "manifest":
        encoded = b" " * (MIB + 1)
    elif case == "zip":
        carrier = b"x" * (8 * MIB + 1)
    elif case == "mutable_manifest":
        encoded = bytearray(encoded)
    elif case == "mutable_zip":
        carrier = bytearray(carrier)
    elif case == "duplicate_json":
        encoded = b'{"schema_version":1,"schema_version":1}'
    elif case == "invalid_json":
        encoded = b"\xff"
    elif case == "nonfinite":
        encoded = b'{"schema_version":NaN}'
    elif case == "deep":
        encoded = b"[" * 2000 + b"0" + b"]" * 2000
    else:
        encoded = encoded.replace(b'"schema_version":1', b'"schema_version":1.0')
    with pytest.raises(ValueError, match="extension_"):
        inspect_upload_package(encoded, carrier)


def test_errors_do_not_include_uploaded_content_or_schema_exception():
    marker = "UNTRUSTED_TEST_TEXT"
    carrier = archive({"SKILL.md": marker.encode()})
    value = manifest(carrier, {"SKILL.md": marker.encode()})
    value["unexpected"] = marker
    with pytest.raises(ValueError) as caught:
        inspect(carrier, value)
    assert marker not in "".join(traceback.format_exception(caught.value))
    assert str(caught.value) == "extension_manifest"


def test_all_record_layout_is_checked_before_first_decompression(monkeypatch):
    carrier = archive()
    _, central, _ = positions(carrier)
    second = central + 46 + len("alpha/SKILL.md")
    carrier = changed(carrier, second + 30, "<H", 1)

    def forbidden(*args, **kwargs):
        pytest.fail("decompression must not begin before all headers pass")

    monkeypatch.setattr(zlib, "decompressobj", forbidden)
    with pytest.raises(ValueError, match="extension_zip_profile$"):
        inspect(carrier)


def test_exact_manifest_limit_and_canonical_identity():
    carrier = archive()
    encoded = canonical_json(manifest(carrier))
    padded = encoded + b" " * (MIB - len(encoded))
    assert inspect_upload_package(padded, carrier).manifest_digest == digest(encoded)


def test_exact_carrier_byte_limit():
    # Stored local/central records have fixed overhead with no extras or comments.
    files = {"SKILL.md": b"x" * MIB} | {f"{n}.txt": b"x" * MIB for n in range(6)}
    files["tail.txt"] = b""
    overhead = len(archive(dict.fromkeys(files, b""), method=zipfile.ZIP_STORED))
    files["tail.txt"] = b"x" * (MIB - overhead)
    carrier = archive(files, method=zipfile.ZIP_STORED)
    assert len(carrier) == 8 * MIB
    assert len(inspect(carrier, files=files).files) == 8


@pytest.mark.parametrize("case", ["crc", "size", "flags"])
def test_stored_entries_cannot_bypass_integrity_or_method_flags(case):
    carrier = archive(method=zipfile.ZIP_STORED)
    if case == "crc":
        carrier = same_headers(carrier, 14, 16, "<I", 0)
    elif case == "size":
        carrier = same_headers(carrier, 22, 24, "<I", 0)
    else:
        carrier = same_headers(carrier, 6, 8, "<H", 2)
    with pytest.raises(ValueError, match="extension_(file_crc|file_size|zip_profile)$"):
        inspect(carrier)


def test_dos_regular_file_attribute_profile():
    files = {"SKILL.md": b"text"}
    carrier = archive(files)
    _, central, _ = positions(carrier)
    carrier = changed(carrier, central + 4, "<H", 20)
    carrier = changed(carrier, central + 38, "<I", 0x21)
    assert inspect(carrier, files=files).qualified_for_runtime is False


def test_duplicate_archive_member_rejected_even_with_identical_content():
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as writer, pytest.warns(UserWarning, match="Duplicate name"):
        writer.writestr("SKILL.md", b"text")
        writer.writestr("SKILL.md", b"text")
    with pytest.raises(ValueError, match="extension_file_alias$"):
        inspect(output.getvalue(), files={"SKILL.md": b"text"})
