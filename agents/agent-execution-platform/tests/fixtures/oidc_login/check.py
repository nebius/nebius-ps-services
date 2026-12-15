#!/usr/bin/env python3
"""Frozen OIDC-01 oracle composition; local source proof, never production authority.

Public modes require the exact admitted collection record. `_collect` observes
case identities only and cannot return acceptance. Original OIDC-02 and inherited
validators run unchanged in the same immutable source snapshot. Raw process
output is hashed, drained and discarded; only bounded sanitized detail persists.
"""

from __future__ import annotations

import contextlib
import datetime
import hashlib
import html
import importlib.util
import json
import os
import posixpath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.parse
import uuid
from html.parser import HTMLParser
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
PUBLIC = {
    "connections",
    "identity",
    "credentials",
    "freshness",
    "components",
    "implementation",
    "all",
}
LEAVES = ("connections", "identity", "credentials", "freshness")
MAX_RECORD = 2 * 1024 * 1024
MAX_RECORDS = 4096
MAX_RETAINED = 256 * 1024 * 1024
INVENTORY_SCHEMA = "aep/oidc-login-inventory-v1"
COLLECTION_SCHEMA = "aep/oidc-login-collection-v1"
_BASE = None
BOOTSTRAP_DRIVERS = {
    "tools/foundation-validation/check.py": {
        "sha256": "1115b463a7ef385f360a8d11cf5f2e5139d6387e9e0617624ca879949dc11452",
        "mode": 420,
    },
    "tools/oidc-profile-validation/check.py": {
        "sha256": "8b334b789f1356063492c4d3df6968ce6a8bc79f8b07d88f808d1f22009e1c5b",
        "mode": 420,
    },
}
# Reviewed current callers are exact postimages of these retained inventory rows.
# This does not rewrite the original inventory or accept both source versions.
CURRENT_POSTIMAGES = {
    "tests/fixtures/oidc_login/identity.py": {
        "original": {
            "mode": 420,
            "sha256": "02757b5b874f4b3c95fe64799b9b90a372bfe26f52907634695a73324a3b1cf7",
        },
        "sha256": "edaf12743045a8965dc85a29d2c0c618b9b127e69ecd1ceb157997af72b24d5e",
    },
    "tests/integration/backend/test_login_identity.py": {
        "original": {
            "mode": 420,
            "sha256": "aeb3e19d7f55cbda2eaf8e99434e34f79782a65ba9d8c04b04a1d126f2dd98cb",
        },
        "sha256": "77a1751f3f7ab918f2ca1a646582ad0793b8f3fc3cdce71b30b4b522407dcffc",
    },
    "tools/foundation-validation/check.py": {
        "original": {
            "mode": 420,
            "sha256": "1115b463a7ef385f360a8d11cf5f2e5139d6387e9e0617624ca879949dc11452",
        },
        "sha256": "969a9f4bee237cc5004bc37c139acd835976ba3bf0d979030f0bdfd54e97f696",
    },
    "tests/fixtures/foundation.py": {
        "original": {
            "mode": 420,
            "sha256": "dd48e74ba211bb4b935b62dbe13bf6ea0b8e7751e540205fbb8bf9694731f7a5",
        },
        "sha256": "70b9db7ad5ccf5bda6e046ed1377de5b469ad3aea34328f7f502a49b45aa147d",
    },
    "tests/integration/test_domain_storage_oracle.py": {
        "original": {
            "mode": 420,
            "sha256": "e7f244a861c6304a122526294ef51293c5cd44eae4d6c42202d0f05712391205",
        },
        "sha256": "b47218fecb6eab678e5f077b77efedc6f945708f97f787c2c144061cf69d0014",
    },
    "tests/integration/test_foundation_oracle.py": {
        "original": {
            "mode": 420,
            "sha256": "04eca19bf03af2313483128023449a2aa1f0e8be0fe2f14885adbfb572262c0f",
        },
        "sha256": "bbb11618afec4a89aef0aec3f78941f763aeabe7050ffc1dd74ccf89d39b2f34",
    },
    "tests/fixtures/oidc_login/full_runtime.py": {
        "original": {
            "mode": 420,
            "sha256": "7423cfab6f54c5c7cf406dcdf8ca51586eec7bde28ba77986aa6a849e0b99130",
        },
        "sha256": "59c17a78d3099df0b00b283c7462573482b287775523f8b4101c7a1d81efc3ad",
    },
    "tests/fixtures/oidc_profile.py": {
        "original": {
            "mode": 420,
            "sha256": "3ab9342098908e68b99ed2e02fc7ba5be4d3ffb0c6331d4686506c907ff16771",
        },
        "sha256": "5fc8c9c0a361caaa2ab1dc82150b1e2f24d3080ea27983954c4067f0599a16ee",
    },
    "tests/integration/backend/test_issuer_limits.py": {
        "original": {
            "mode": 420,
            "sha256": "4a581671b023151e0987001405595aaa648ab0d3643c64e25478dc2cd87a727a",
        },
        "sha256": "6b70e2332d50119f71b2116cbeaf9d1ec0f23370279a5b40d96ec854b16e35e5",
    },
}
_BASE_SOURCE_SHA256 = BOOTSTRAP_DRIVERS["tools/oidc-profile-validation/check.py"]["sha256"]
_INVENTORY = None

# A deliberate current tool qualification, not an alternative historical runtime.
# The original manifest and all 1,403 package records remain byte-identical.
CURRENT_MARKDOWN_NODE = {
    "original_manifest_sha256": "01481a64f873779464f3f27fa9d5f38735c560dde1847c79e9cbda4c60210c07",
    "original_node_sha256": "baf711fcb4123b962f3bc68558ff3f757fdc1186964911d31f31f794a56df1c9",
    "sha256": "266dec4dce3a6cdcf5cdc38722a00cf5ae6a12cc51068d2a227655bbb75751ec",
    "version": "v26.13.1",
    "platform": "darwin",
    "architecture": "arm64",
    "archive_url": "https://nodejs.org/dist/v26.13.1/node-v26.13.1-darwin-arm64.tar.gz",
    "archive_sha256": "aec2514ea1ceb2ba52455e9ec65986f6749a06dd759e5db2a72e6889668c9735",
}


class DriverError(RuntimeError):
    """Fixed, nonsecret diagnostic category only."""


def need(value, category):
    if not value:
        raise DriverError(category)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(value):
    return (
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n"
    ).encode()


def now():
    return datetime.datetime.now(datetime.UTC).isoformat()


def bounded_bytes(path, *, private=False):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        before = os.fstat(stream.fileno())
        need(stat.S_ISREG(before.st_mode) and before.st_nlink == 1, "unsafe-input-file")
        if private:
            need(
                before.st_uid == os.geteuid() and stat.S_IMODE(before.st_mode) == 0o600,
                "unsafe-private-record",
            )
        raw = stream.read(MAX_RECORD + 1)
        after = os.fstat(stream.fileno())
        need(
            len(raw) <= MAX_RECORD
            and (
                before.st_dev,
                before.st_ino,
                before.st_size,
                before.st_mtime_ns,
                before.st_ctime_ns,
            )
            == (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns),
            "input-drift-or-bound",
        )
        return raw


def document(path):
    def pairs(items):
        result = {}
        for key, value in items:
            need(key not in result, "duplicate-json-key")
            result[key] = value
        return result

    return json.loads(bounded_bytes(path), object_pairs_hook=pairs)


def relative(value):
    path = Path(value)
    need(
        isinstance(value, str)
        and value
        and path.as_posix() == value
        and not path.is_absolute()
        and not {"..", ".git"}.intersection(path.parts),
        "unsafe-source-path",
    )
    return path


def bootstrap_sources(root):
    """Verify both accepted owners without importing either source reader."""
    result = {}
    for name, expected in BOOTSTRAP_DRIVERS.items():
        postimage = CURRENT_POSTIMAGES.get(name)
        if postimage is not None:
            need(postimage["original"] == expected, "bootstrap-original-binding")
        expected_digest = (postimage or expected)["sha256"]
        relative_path = relative(name)
        parent = directory_descriptor(root / relative_path.parent)
        try:
            descriptor = os.open(
                relative_path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent
            )
            with os.fdopen(descriptor, "rb") as stream:
                before = os.fstat(stream.fileno())
                need(
                    stat.S_ISREG(before.st_mode)
                    and before.st_uid == os.geteuid()
                    and before.st_nlink == 1
                    and stat.S_IMODE(before.st_mode) == expected["mode"]
                    and before.st_size <= MAX_RECORD,
                    "unsafe-bootstrap-driver",
                )
                raw = stream.read(MAX_RECORD + 1)
                after = os.fstat(stream.fileno())
                bound = os.stat(relative_path.name, dir_fd=parent, follow_symlinks=False)

                def identity(info):
                    return (
                        info.st_dev,
                        info.st_ino,
                        info.st_mode,
                        info.st_uid,
                        info.st_nlink,
                        info.st_size,
                        info.st_mtime_ns,
                        info.st_ctime_ns,
                    )

                need(
                    len(raw) <= MAX_RECORD
                    and identity(before) == identity(after) == identity(bound)
                    and digest(raw) == expected_digest,
                    "bootstrap-driver-drift",
                )
                result[name] = raw
        finally:
            os.close(parent)
    return result


def load(root, relative_path, name):
    need(relative_path in BOOTSTRAP_DRIVERS, "unsupported-bootstrap-driver")
    sources = bootstrap_sources(root)
    path = root / relative_path
    spec = importlib.util.spec_from_file_location(name, path)
    need(spec is not None and spec.loader is not None, "driver-module-unavailable")
    module = importlib.util.module_from_spec(spec)
    exec(compile(sources[relative_path], str(path), "exec"), module.__dict__)
    need(bootstrap_sources(root) == sources, "loaded-driver-source-drift")
    return module


def inventory(root):
    # Retain the original inventory and case identities byte for byte. Reviewed
    # current callers must still identify their exact historical rows and modes.
    raw_inventory = bounded_bytes(root / "tests/fixtures/oidc_login/inventory.json")
    need(
        digest(raw_inventory) == "35fe758759c830a96988dee1bea8bd0833930dccb1fccfc213e48ca26112584d",
        "original-inventory-binding",
    )
    value = json.loads(raw_inventory)
    for name, binding in CURRENT_POSTIMAGES.items():
        need(
            value["files"].get(name) == binding["original"],
            "original-historical-caller-binding",
        )
    need(
        value.get("schema") == INVENTORY_SCHEMA and set(value["groups"]) == {*LEAVES, "runtime"},
        "inventory-schema",
    )
    need(
        all(value["files"].get(name) == row for name, row in BOOTSTRAP_DRIVERS.items()),
        "bootstrap-inventory-binding",
    )
    reader = load(root, "tools/foundation-validation/check.py", "login_inventory_reader")
    for name, row in value["files"].items():
        # Read every parent without following a symlink, through the unchanged
        # source reader used by the original acceptance driver.
        raw, mode = reader.candidate_file(root, relative(name))
        expected = CURRENT_POSTIMAGES.get(name, row)["sha256"]
        need(digest(raw) == expected and mode == row["mode"], "frozen-input-drift")
    for group in value["groups"].values():
        need(
            0 < group["count"] <= 2048 and len(group["cases"]) == group["count"],
            "case-inventory-bound",
        )
        need(
            len({case["case_id"] for case in group["cases"]}) == group["count"],
            "duplicate-case-identity",
        )
    return value


def case_key(path, name, indices):
    suffix = (
        ",".join(f"{key}={value}" for key, value in sorted(indices.items())) or "unparameterized"
    )
    return f"{path}::{name}::{suffix}"


def parameter_indices(item):
    """Bind unchanged direct decorator values to their original row positions.

    Pytest's private callspec indices can describe a flattened Cartesian
    product. Match the actual parameter objects instead; equality could merge
    distinct obligations such as False and 0 or invoke arbitrary user code.
    Ambiguous rows and undeclared parameters are not admissible identities.
    """
    callspec = getattr(item, "callspec", None)
    params = {} if callspec is None else callspec.params
    need(isinstance(params, dict), "case-parameters")
    indices = {}
    for marker in item.iter_markers("parametrize"):
        need(len(marker.args) == 2 and not marker.kwargs.get("indirect"), "case-declaration")
        declared, rows = marker.args
        names = (
            [name.strip() for name in declared.split(",")]
            if isinstance(declared, str)
            else list(declared)
        )
        need(
            names
            and all(isinstance(name, str) and name.isidentifier() for name in names)
            and len(set(names)) == len(names)
            and not set(names).intersection(indices)
            and set(names) <= set(params)
            and isinstance(rows, (list, tuple))
            and 0 < len(rows) <= 2048,
            "case-declaration",
        )
        single = isinstance(declared, str) and len(names) == 1
        matches = []
        for position, row in enumerate(rows):
            values = (row,) if single else row
            need(isinstance(values, (list, tuple)) and len(values) == len(names), "case-row")
            if all(params[name] is value for name, value in zip(names, values, strict=True)):
                matches.append(position)
        need(len(matches) == 1, "case-parameter-bijection")
        indices.update({name: matches[0] for name in names})
    need(set(indices) == set(params), "case-parameter-closure")
    return indices


def expected_cases(value, groups):
    return {
        case["case_id"]: {"path": value["groups"][group]["path"], **case}
        for group in groups
        for case in value["groups"][group]["cases"]
    }


def collection(root, value):
    path = root / "tests/fixtures/oidc_login/collection.json"
    need(path.is_file(), "admitted-collection-required")
    result = document(path)
    need(
        result.get("schema") == COLLECTION_SCHEMA
        and result.get("inventory_sha256") == digest(encode(value)),
        "collection-source-binding",
    )
    expected = expected_cases(value, [*LEAVES, "runtime"])
    rows = result.get("cases")
    need(isinstance(rows, list) and len(rows) == len(expected), "collection-case-closure")
    observed = {}
    for row in rows:
        need(isinstance(row, dict) and set(row) == {"case_id", "node_id"}, "collection-row-shape")
        identity, node = row["case_id"], row["node_id"]
        need(
            identity in expected
            and identity not in observed
            and isinstance(node, str)
            and len(node) <= 2048
            and node.startswith(expected[identity]["path"] + "::"),
            "collection-case-identity",
        )
        observed[identity] = node
    need(len(set(observed.values())) == len(observed), "collection-node-identity")
    return observed


def pytest_entry(group, *, collect_only=False):
    """Pytest runs only in an admitted child; collection never runs test fixtures."""
    import pytest

    value = inventory(PROJECT)
    groups = [*LEAVES, "runtime"] if collect_only else [group]
    expected = expected_cases(value, groups)
    admitted = None if collect_only else collection(PROJECT, value)
    selected = sorted({row["path"] for row in expected.values()})

    class Observer:
        def __init__(self):
            self.nodes, self.passed, self.problems = {}, set(), []
            self.problem_count = 0

        def problem(self, category, *, identity=None, phase=None, exception=None, frames=None):
            self.problem_count += 1
            if len(self.problems) < 200:
                self.problems.append(
                    {
                        "category": category,
                        "case_id": identity,
                        "phase": phase,
                        "exception": exception,
                        "frames": frames or [],
                    }
                )

        def pytest_collection_modifyitems(self, items):
            for item in items:
                try:
                    path = Path(str(item.path)).resolve().relative_to(PROJECT).as_posix()
                    indices = parameter_indices(item)
                    identity = case_key(path, item.originalname or item.name, indices)
                    need(
                        identity in expected and identity not in self.nodes,
                        "unexpected-collected-case",
                    )
                    if admitted is not None:
                        need(admitted[identity] == item.nodeid, "collected-node-drift")
                    self.nodes[identity] = item.nodeid
                except (ValueError, TypeError, DriverError):
                    self.problem("collection-identity", phase="collection")

        @pytest.hookimpl(hookwrapper=True)
        def pytest_runtest_makereport(self, item, call):
            report = (yield).get_result()
            identity = next((key for key, node in self.nodes.items() if node == item.nodeid), None)
            failed = report.outcome != "passed" or hasattr(report, "wasxfail")
            if call.when == "call" and not failed and identity is not None:
                self.passed.add(identity)
            if failed:
                frames, error = [], None
                if call.excinfo is not None:
                    candidate = type(call.excinfo.value).__name__
                    if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", candidate):
                        error = candidate
                    for entry in call.excinfo.traceback:
                        with contextlib.suppress(ValueError):
                            path = Path(str(entry.path)).resolve().relative_to(PROJECT).as_posix()
                            if re.fullmatch(
                                r"(?:src|tests|deployment|tools)/[A-Za-z0-9_./-]+\.py", path
                            ):
                                frames.append({"file": path, "line": entry.lineno + 1})
                self.problem(
                    "test-report",
                    identity=identity,
                    phase=call.when,
                    exception=error,
                    frames=frames[-8:],
                )

        def pytest_collectreport(self, report):
            if report.outcome != "passed":
                self.problem("collection-error", phase="collection")

    observer = Observer()
    args = ["-p", "no:cacheprovider", *selected]
    if collect_only:
        args += [
            "--collect-only",
            "-m",
            "unit or integration or external or not (unit or integration or external)",
        ]
    elif group == "runtime":
        args += ["-m", "external", "--run-external"]
    else:
        # Preserve socket denial; asyncio's AF_UNIX wakeup is not a network grant.
        args += ["--allow-unix-socket"]
    with (
        open(os.devnull, "w") as sink,
        contextlib.redirect_stdout(sink),
        contextlib.redirect_stderr(sink),
    ):
        code = pytest.main(args, plugins=[observer])
    complete = code == 0 and not observer.problem_count and set(observer.nodes) == set(expected)
    if collect_only:
        need(complete, "collection-incomplete")
        print(
            encode(
                {
                    "schema": COLLECTION_SCHEMA,
                    "inventory_sha256": digest(encode(value)),
                    "cases": [
                        {"case_id": key, "node_id": observer.nodes[key]} for key in sorted(expected)
                    ],
                }
            ).decode(),
            end="",
        )
        return 0
    complete = complete and observer.passed == set(expected)
    print(
        encode(
            {
                "status": "passed" if complete else "failed",
                "mandatory": len(expected),
                "passed": len(observer.passed),
                "missing": sorted(set(expected) - observer.passed),
                "problem_count": observer.problem_count,
                "problems": observer.problems,
            }
        ).decode(),
        end="",
    )
    return 0 if complete else 1


def directory_descriptor(path):
    path = path.absolute()
    descriptor = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[1:]:
            need(part not in {".", ".."}, "unsafe-output-ancestry")
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
            info = os.fstat(descriptor)
            sticky = info.st_uid == 0 and info.st_mode & stat.S_ISVTX
            need(
                info.st_uid in {0, os.geteuid()} and (not info.st_mode & 0o022 or sticky),
                "unsafe-output-ancestry",
            )
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


def private_child(parent, name, *, exclusive=False, build=False):
    need(re.fullmatch(r"[A-Za-z0-9_.-]+", name), "unsafe-output-name")
    try:
        os.mkdir(name, 0o700, dir_fd=parent)
        os.fsync(parent)
    except FileExistsError:
        need(not exclusive, "attempt-already-exists")
    descriptor = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        info = os.fstat(descriptor)
        need(
            info.st_uid == os.geteuid()
            and (not info.st_mode & 0o022 if build else stat.S_IMODE(info.st_mode) == 0o700),
            "unsafe-output-directory",
        )
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


SAFE_ARGUMENTS = frozenset(
    {
        "uv",
        "run",
        "sync",
        "python",
        "3.12",
        "dev",
        "ruff",
        "check",
        "format",
        "mypy",
        "npm",
        "ci",
        "test",
        "build",
        "typecheck",
        "lint",
        "docker",
        "image",
        "ls",
        "rm",
        "inspect",
        "--all",
        "--no-trunc",
        "--filter",
        "--format",
        "--label",
        "--iidfile",
        "--pull=false",
        "--platform=linux/arm64",
        "--frozen",
        "--python",
        "--group",
        "-B",
        "--no-cache",
        "--check",
        "--follow-imports=silent",
        "--config",
        "--",
        "-m",
        "pytest",
        "_pytest",
        "_docs",
        "profile",
        "cache",
        "connections",
        "identity",
        "credentials",
        "freshness",
        "runtime",
        "{{json .ID}}",
        "{{json .}}",
        "all",
        "--run-external",
    }
)


def safe_arg(value, root, work):
    value = str(value)
    for location, label in ((root, "<snapshot>"), (work, "<support>")):
        with contextlib.suppress(ValueError):
            suffix = Path(value).relative_to(location).as_posix()
            if re.fullmatch(r"[A-Za-z0-9_./-]+", suffix):
                return label + "/" + suffix
    if value in SAFE_ARGUMENTS:
        return value
    # Unknown arguments are never retained verbatim, even if alphanumeric.
    return {"argument_sha256": digest(value.encode()), "bytes": len(value.encode())}


def directory_identity(path):
    info = path.lstat()
    need(
        stat.S_ISDIR(info.st_mode)
        and info.st_uid == os.geteuid()
        and stat.S_IMODE(info.st_mode) == 0o700,
        "unsafe-output-directory",
    )
    return info.st_dev, info.st_ino


def retained_inventory(descriptor):
    entries, size = 0, 0

    def visit(parent):
        nonlocal entries, size
        for name in os.listdir(parent):
            info = os.stat(name, dir_fd=parent, follow_symlinks=False)
            need(info.st_uid == os.geteuid(), "diagnostic-owner-drift")
            entries += 1
            need(entries <= MAX_RECORDS, "diagnostic-retention-bound")
            if stat.S_ISDIR(info.st_mode):
                need(stat.S_IMODE(info.st_mode) == 0o700, "diagnostic-directory-mode")
                child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
                try:
                    bound = os.fstat(child)
                    need(
                        (bound.st_dev, bound.st_ino) == (info.st_dev, info.st_ino),
                        "diagnostic-directory-drift",
                    )
                    visit(child)
                finally:
                    os.close(child)
            else:
                need(
                    stat.S_ISREG(info.st_mode)
                    and info.st_nlink == 1
                    and stat.S_IMODE(info.st_mode) == 0o600,
                    "diagnostic-file-custody",
                )
                size += info.st_size
                need(size <= MAX_RETAINED, "diagnostic-retention-bound")

    visit(descriptor)
    return entries, size


class Diagnostics:
    def __init__(self, value=None):
        descriptors = [directory_descriptor(PROJECT)]
        try:
            descriptors.append(private_child(descriptors[-1], "build", build=True))
            descriptors.append(private_child(descriptors[-1], "oidc-login-validation"))
            name = "attempt-" + uuid.uuid4().hex
            self.descriptor = private_child(descriptors[-1], name, exclusive=True)
            self.directory = PROJECT / "build/oidc-login-validation" / name
        finally:
            for descriptor in reversed(descriptors):
                os.close(descriptor)
        self.identity, self.ordinal, self.first_failure, self.context = None, 0, None, None
        self.case_ids = set() if value is None else set(expected_cases(value, [*LEAVES, "runtime"]))
        self.directory_binding = directory_identity(self.directory)
        self.retained_bytes = 0
        self.snapshot_root = None

    def record(self, stage, code, *, capture=None, result=None, category=None):
        need(re.fullmatch(r"[A-Za-z0-9_-]{1,120}", stage), "unsafe-stage-name")
        need(
            directory_identity(self.directory) == self.directory_binding,
            "diagnostic-directory-replaced",
        )
        observed = directory_descriptor(self.directory)
        try:
            info = os.fstat(observed)
            need(
                (info.st_dev, info.st_ino) == self.directory_binding,
                "diagnostic-directory-replaced",
            )
        finally:
            os.close(observed)
        entries, retained = retained_inventory(self.descriptor)
        self.ordinal += 1
        need(self.ordinal <= MAX_RECORDS, "diagnostic-count-bound")
        if code != 0 and self.first_failure is None:
            self.first_failure = {"stage": stage, "ordinal": self.ordinal, "category": category}
        row = {
            "schema": "aep/oidc-login-validation-stage-v1",
            "snapshot": self.identity,
            "ordinal": self.ordinal,
            "stage": stage,
            "exit_code": code,
            "category": category,
            "observed_at": now(),
            "first_failure": self.first_failure,
            "raw_output_retained": False,
        }
        if self.context is not None:
            row["command"] = {**self.context, "ended_at": now()}
        if capture is not None:
            allowed = {
                "stdout_bytes",
                "stderr_bytes",
                "stdout_sha256",
                "stderr_sha256",
                "capture_interrupted",
                "cooperative_cleanup_verified",
                "cancellation_escalated",
                "artifact_bytes",
                "artifact_sha256",
                "endpoint_sha256",
                "local_unix",
                "lease_sha256",
            }
            need(set(capture) <= allowed, "capture-schema")
            row["capture"] = capture
            row["output_complete"] = capture.get("capture_interrupted") is False
        if result is not None:
            # Preserve the original sanitizer for inherited reports. Our own
            # reporter uses fixed inventory case IDs and no exception messages.
            safe = _BASE.safe_result(result)
            if isinstance(result, dict) and isinstance(result.get("problems"), list):
                for original, sanitized in zip(
                    result["problems"][:200], safe.get("problems", []), strict=False
                ):
                    if (
                        isinstance(original, dict)
                        and isinstance(original.get("case_id"), str)
                        and original["case_id"] in self.case_ids
                    ):
                        sanitized["case_id"] = original["case_id"]
                    if isinstance(original, dict) and original.get("exception") in {
                        "LoginContractError",
                        "DriverError",
                    }:
                        sanitized["exception"] = original["exception"]
            if isinstance(result, dict) and isinstance(result.get("missing"), list):
                safe["missing"] = [
                    item
                    if isinstance(item, str) and item in self.case_ids
                    else {"case_sha256": digest(str(item).encode())}
                    for item in result["missing"][:200]
                ]
            row["result"] = safe
        raw = encode(row)
        need(
            len(raw) <= MAX_RECORD
            and retained + len(raw) <= MAX_RETAINED
            and entries + 1 <= MAX_RECORDS,
            "diagnostic-byte-bound",
        )
        path = self.directory / f"stage-{self.ordinal:04d}.json"
        descriptor = os.open(
            path.name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=self.descriptor,
        )
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.fsync(self.descriptor)
        print(json.dumps({"stage": stage, "exit_code": code, "report": str(path)}), flush=True)

    def __enter__(self):
        return self

    def __exit__(self, *_error):
        os.close(self.descriptor)


def bind_inherited_loaders(base, root):
    """Guard the two known owners at this one immutable snapshot root."""
    original = base.load_module
    expected = {root / name: name for name in BOOTSTRAP_DRIVERS}

    def guarded(path, name):
        target = Path(path)
        resolved = target.resolve(strict=False)
        recognized = any(
            candidate.parts[-len(Path(relative_name).parts) :] == Path(relative_name).parts
            for candidate in (target, resolved)
            for relative_name in BOOTSTRAP_DRIVERS
        )
        # A different spelling or symlink to a recognized owner cannot obtain
        # the ordinary unguarded loader path. Never fall back after recognition.
        alias = resolved in expected
        if recognized or alias:
            need(
                target.is_absolute() and ".." not in target.parts and target in expected,
                "inherited-owner-root-or-alias",
            )
            return load(root, expected[target], name)
        return original(path, name)

    base.load_module = guarded


def install_command_observer(base, diagnostics):
    original = base.command

    def observed(root, stage, argv, current, work, **kwargs):
        need(diagnostics.snapshot_root is not None, "snapshot-root-unbound")
        bootstrap_sources(diagnostics.snapshot_root)
        previous = diagnostics.context
        diagnostics.context = {
            "argv": [safe_arg(arg, root, work) for arg in argv],
            "cwd": safe_arg(str(root), root, work),
            "started_at": now(),
        }
        try:
            return original(root, stage, argv, current, work, **kwargs)
        finally:
            diagnostics.context = previous
            bootstrap_sources(diagnostics.snapshot_root)

    base.command = observed


def component(root, group, diagnostics, work, value):
    python = ["uv", "run", "--frozen", "--python", "3.12", "--group", "dev"]
    if group == "identity":
        _BASE.local_docker(root, diagnostics, work)
    _BASE.command(
        root,
        group + "-independent-oracle",
        [
            *python,
            "python",
            "-B",
            str(root / "tests/fixtures/oidc_login/check.py"),
            "_pytest",
            group,
        ],
        diagnostics,
        work,
        json_output=True,
        report_kind="pytest",
    )
    paths = value["groups"][group]["static_paths"]
    for label, args in (
        ("lint", ["ruff", "check", "--no-cache"]),
        ("format", ["ruff", "format", "--check", "--no-cache"]),
    ):
        _BASE.command(root, group + "-" + label, [*python, *args, *paths], diagnostics, work)
    _BASE.command(
        root,
        group + "-types",
        [*python, "mypy", "--follow-imports=silent", *value["groups"][group]["product_paths"]],
        diagnostics,
        work,
    )


def full_runtime(root, manifest, diagnostics, work):
    context = work / "login-build-context"
    context.mkdir(mode=0o700)
    image_id = None
    try:
        image_id = _BASE.build_runtime(root, context, manifest, diagnostics, work)
        _BASE.verify_snapshot(root, manifest)
        _BASE.command(
            root,
            "oidc-login-real-network-oracle",
            [
                "uv",
                "run",
                "--frozen",
                "--python",
                "3.12",
                "--group",
                "dev",
                "python",
                "-B",
                str(root / "tests/fixtures/oidc_login/check.py"),
                "_pytest",
                "runtime",
            ],
            diagnostics,
            work,
            json_output=True,
            report_kind="pytest",
            extra={
                "AEP_OIDC_RUNTIME_IMAGE": image_id,
                "AEP_OIDC_SOURCE_MANIFEST_SHA256": diagnostics.identity["source_manifest_sha256"],
                "AEP_OIDC_DIAGNOSTICS_DIR": str(diagnostics.directory),
            },
        )
        _BASE.verify_snapshot(root, manifest)
    finally:
        if image_id is None and (context / "image-id").is_file():
            recorded = bounded_bytes(context / "image-id").decode().strip()
            if re.fullmatch(r"sha256:[0-9a-f]{64}", recorded):
                image_id = recorded
        if image_id is None:
            owned = _BASE.command(
                root,
                "login-runtime-image-discover",
                [
                    "docker",
                    "image",
                    "ls",
                    "--all",
                    "--no-trunc",
                    "--filter",
                    "label=aep.oidc.owner-sha256=" + diagnostics.identity["instance_sha256"],
                    "--format",
                    "{{json .ID}}",
                ],
                diagnostics,
                work,
                timeout=60,
                json_output=True,
                json_lines=True,
            )
            need(
                isinstance(owned, list)
                and len(owned) <= 1
                and all(
                    isinstance(item, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", item)
                    for item in owned
                ),
                "image-cleanup-ownership",
            )
            image_id = owned[0] if owned else None
        if image_id is not None:
            _BASE.cleanup_image(root, image_id, diagnostics, work)


def file_sha256(path, limit):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        before = os.fstat(stream.fileno())
        need(stat.S_ISREG(before.st_mode) and before.st_size <= limit, "tool-file-bound")
        value, size = hashlib.sha256(), 0
        while chunk := stream.read(65536):
            size += len(chunk)
            need(size <= limit, "tool-file-bound")
            value.update(chunk)
        after = os.fstat(stream.fileno())
        need(
            (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns)
            == (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns),
            "tool-file-drift",
        )
        return value.hexdigest(), size, stat.S_IMODE(before.st_mode)


def markdown_inventory(rows):
    """Validate complete unique path identities without making traversal order authority."""
    need(isinstance(rows, list) and 0 < len(rows) <= 4096, "markdownlint-inventory-bound")
    result = {}
    for row in rows:
        need(isinstance(row, dict), "markdownlint-inventory-row")
        name = row.get("path")
        need(
            isinstance(name, str)
            and 0 < len(name) <= 4096
            and name != "."
            and "\\" not in name
            and not any(
                ord(char) < 32 or ord(char) == 127 or 0xD800 <= ord(char) <= 0xDFFF for char in name
            )
            and Path(name).as_posix() == name
            and not Path(name).is_absolute()
            and not {"..", "."}.intersection(Path(name).parts)
            and name not in result,
            "markdownlint-inventory-path",
        )
        if row.get("kind") == "file":
            need(
                set(row) == {"path", "kind", "bytes", "mode", "sha256"}
                and type(row["bytes"]) is int
                and 0 <= row["bytes"] <= 1024 * 1024
                and type(row["mode"]) is int
                and 0 <= row["mode"] <= 0o777
                and isinstance(row["sha256"], str)
                and re.fullmatch(r"[0-9a-f]{64}", row["sha256"]) is not None,
                "markdownlint-inventory-file",
            )
        else:
            target = row.get("target")
            need(
                set(row) == {"path", "kind", "target"}
                and row["kind"] == "symlink"
                and isinstance(target, str)
                and 0 < len(target) <= 4096
                and "\\" not in target
                and not any(
                    ord(char) < 32 or ord(char) == 127 or 0xD800 <= ord(char) <= 0xDFFF
                    for char in target
                )
                and not Path(target).is_absolute(),
                "markdownlint-inventory-link",
            )
            resolved = posixpath.normpath(posixpath.join(posixpath.dirname(name), target))
            need(resolved != ".." and not resolved.startswith("../"), "markdownlint-inventory-link")
        result[name] = row
    return result


def markdown_tool(root, value):
    manifest = root / relative(value["markdownlint_file"])
    raw_manifest = bounded_bytes(manifest)
    need(
        digest(raw_manifest) == CURRENT_MARKDOWN_NODE["original_manifest_sha256"],
        "markdownlint-original-manifest-binding",
    )
    tool = json.loads(raw_manifest)
    need(tool.get("schema") == "aep/oidc-login-markdown-tool-v1", "markdownlint-binding-schema")
    expected = markdown_inventory(tool["package_inventory"])
    need(
        tool["node_sha256"] == CURRENT_MARKDOWN_NODE["original_node_sha256"]
        and tool["node_version"] == CURRENT_MARKDOWN_NODE["version"]
        and len(expected) == tool["package_file_count"]
        and sum(row.get("bytes", 0) for row in expected.values()) == tool["package_bytes"]
        and digest(encode(tool["package_inventory"])) == tool["package_tree_sha256"],
        "markdownlint-original-inventory-binding",
    )
    executable, node = shutil.which("markdownlint"), shutil.which("node")
    need(executable is not None and node is not None, "markdownlint-unavailable")
    entry, runtime = Path(executable).resolve(), Path(node).resolve()
    package = entry.parent
    need(
        entry.name == tool["entry_relative"]
        and file_sha256(entry, 1024 * 1024)[0] == tool["executable_sha256"]
        and file_sha256(runtime, 256 * 1024 * 1024)[0] == CURRENT_MARKDOWN_NODE["sha256"],
        "markdownlint-runtime-identity",
    )
    rows, total = [], 0
    for parent, dirs, files in os.walk(package, followlinks=False):
        for name in [*dirs, *files]:
            path = Path(parent) / name
            info = path.lstat()
            if stat.S_ISDIR(info.st_mode):
                continue
            relative_path = path.relative_to(package).as_posix()
            if stat.S_ISLNK(info.st_mode):
                need(path.resolve().is_relative_to(package), "markdownlint-package-link")
                row = {"path": relative_path, "kind": "symlink", "target": os.readlink(path)}
            else:
                sha, size, bits = file_sha256(path, 1024 * 1024)
                total += size
                row = {
                    "path": relative_path,
                    "kind": "file",
                    "bytes": size,
                    "mode": bits,
                    "sha256": sha,
                }
            rows.append(row)
            need(len(rows) <= 4096 and total <= 32 * 1024 * 1024, "markdownlint-package-bound")
    need(
        markdown_inventory(rows) == expected
        and len(rows) == tool["package_file_count"]
        and total == tool["package_bytes"],
        "markdownlint-package-identity",
    )
    try:
        observed = subprocess.run(
            [
                str(runtime),
                "-p",
                "JSON.stringify({version:process.version,platform:process.platform,arch:process.arch})",
            ],
            capture_output=True,
            check=False,
            timeout=10,
            env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
        )
        need(
            observed.returncode == 0 and not observed.stderr and len(observed.stdout) <= 1024,
            "markdownlint-runtime-observation",
        )
        identity = json.loads(observed.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise DriverError("markdownlint-runtime-observation") from None
    need(
        identity
        == {
            "version": CURRENT_MARKDOWN_NODE["version"],
            "platform": CURRENT_MARKDOWN_NODE["platform"],
            "arch": CURRENT_MARKDOWN_NODE["architecture"],
        }
        and file_sha256(runtime, 256 * 1024 * 1024)[0] == CURRENT_MARKDOWN_NODE["sha256"],
        "markdownlint-current-runtime-binding",
    )
    return str(entry)


def documents(root, diagnostics, work, value):
    config = work / "outer-markdownlint.json"
    executable = markdown_tool(root, value)
    # Keep the configured Markdown linter. No package install or parser substitute.
    _BASE.command(
        root,
        "login-docs-markdownlint",
        [executable, "--config", str(config), *value["documentation"]["files"]],
        diagnostics,
        work,
    )
    need(markdown_tool(root, value) == executable, "markdownlint-post-command-drift")
    _BASE.command(
        root,
        "login-docs-links-topics",
        [
            "uv",
            "run",
            "--frozen",
            "--python",
            "3.12",
            "--group",
            "dev",
            "python",
            "-B",
            str(root / "tests/fixtures/oidc_login/check.py"),
            "_docs",
        ],
        diagnostics,
        work,
        json_output=True,
        report_kind="pytest",
    )


class DocumentHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links, self.anchors = [], set()

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if value is None:
                continue
            if key == "id" or tag == "a" and key == "name":
                self.anchors.add(value)
            if key in {"href", "src"}:
                self.links.append(value)


def prose(text):
    lines, fence = [], None
    for line in text.splitlines():
        match = re.match("^ {0,3}(" + chr(96) + r"{3,}|~{3,})", line)
        if match:
            token = match[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            lines.append("")
        elif fence is not None or line.startswith("    ") or line.startswith("\t"):
            lines.append("")
        else:
            lines.append(line)
    need(fence is None, "documentation-unclosed-fence")
    return "\n".join(lines)


def link_targets(text):
    text = prose(text)
    parser = DocumentHTML()
    parser.feed(text)
    targets = list(parser.links)
    definitions = {}
    for match in re.finditer(r"^ {0,3}\[([^\]\n]+)\]:\s*(<[^>\n]+>|\S+)", text, re.MULTILINE):
        key = " ".join(match[1].split()).casefold()
        need(key not in definitions, "documentation-duplicate-link-definition")
        definitions[key] = match[2].strip("<>")
    targets.extend(definitions.values())
    text = re.sub(r"^ {0,3}\[[^\]\n]+\]:.*$", "", text, flags=re.MULTILINE)
    text = re.sub("(" + chr(96) + r"+)(.*?)\1", "", text)
    for offset, char in enumerate(text):
        if char != "[" or offset and text[offset - 1] == "\\":
            continue
        depth, end = 1, offset + 1
        while end < len(text) and depth:
            if text[end] == "\\":
                end += 2
                continue
            depth += (text[end] == "[") - (text[end] == "]")
            end += 1
        if depth:
            continue
        label = text[offset + 1 : end - 1]
        if end < len(text) and text[end] == "(":
            begin, depth, cursor = end + 1, 1, end + 1
            while cursor < len(text) and depth:
                if text[cursor] == "\\":
                    cursor += 2
                    continue
                depth += (text[cursor] == "(") - (text[cursor] == ")")
                cursor += 1
            need(depth == 0, "documentation-unclosed-link")
            payload = text[begin : cursor - 1].strip()
            match = re.fullmatch(r"(<[^>]+>|\S+?)(?:\s+[\"'].*[\"'])?", payload)
            need(match is not None, "documentation-unsupported-link")
            targets.append(match[1].strip("<>"))
        elif end < len(text) and text[end] == "[":
            close = text.find("]", end + 1)
            need(close != -1, "documentation-unclosed-reference")
            key = " ".join((text[end + 1 : close] or label).split()).casefold()
            need(key in definitions, "documentation-missing-link-definition")
            targets.append(definitions[key])
        else:
            key = " ".join(label.split()).casefold()
            if key in definitions:
                targets.append(definitions[key])
    return [re.sub(r"\\([\\*_{}\[\]()#+.!<>-])", r"\1", item) for item in targets]


def document_anchors(text):
    text = prose(text)
    parser = DocumentHTML()
    parser.feed(text)
    slugs, occurrences = set(parser.anchors), {}
    headings = re.findall(r"^ {0,3}#{1,6}\s+(.+?)\s*#*\s*$", text, re.MULTILINE)
    headings += re.findall(r"^([^\n]+)\n {0,3}(?:=+|-+)\s*$", text, re.MULTILINE)
    for heading in headings:
        plain = html.unescape(re.sub(r"<[^>]+>", "", heading))
        slug = re.sub(r"[^\w\s-]", "", plain.lower()).replace(" ", "-")
        index = occurrences.get(slug, 0)
        occurrences[slug] = index + 1
        slugs.add(slug + ("-" + str(index) if index else ""))
    return slugs


def docs_entry():
    value = inventory(PROJECT)
    checked = 0
    for name, topics in value["documentation"]["files"].items():
        path = PROJECT / relative(name)
        text = bounded_bytes(path).decode("utf-8")
        need(
            all(topic.casefold() in text.casefold() for topic in topics),
            "documentation-required-topic",
        )
        for target in link_targets(text):
            parsed = urllib.parse.urlsplit(target)
            if parsed.scheme or parsed.netloc:
                continue  # No network or external-link claim.
            linked = (
                Path(os.path.normpath(path.parent / urllib.parse.unquote(parsed.path)))
                if parsed.path
                else path
            )
            need(linked.is_relative_to(PROJECT), "documentation-link-outside-snapshot")
            current = PROJECT
            for part in linked.relative_to(PROJECT).parts:
                current = current / part
                need(not current.is_symlink(), "documentation-symlink-link")
            need(linked.is_file() or linked.is_dir(), "documentation-local-link")
            if parsed.fragment:
                if linked.is_dir():
                    linked = linked / "README.md"
                need(linked.is_file() and not linked.is_symlink(), "documentation-anchor-target")
                content = bounded_bytes(linked).decode("utf-8")
                need(
                    urllib.parse.unquote(parsed.fragment) in document_anchors(content),
                    "documentation-anchor",
                )
            checked += 1
    need(checked > 0, "documentation-empty-links")
    print(
        json.dumps(
            {
                "status": "passed",
                "mandatory": len(value["documentation"]["files"]),
                "passed": len(value["documentation"]["files"]),
                "missing": [],
                "problems": [],
            }
        )
    )
    return 0


def snapshot(mode, diagnostics, value):
    reader = load(PROJECT, "tools/foundation-validation/check.py", "login_snapshot_reader")
    result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=PROJECT,
        capture_output=True,
        check=True,
        text=True,
    )
    source = Path(result.stdout.strip()).resolve()
    scope = PROJECT.relative_to(source)
    listed = reader.candidate_files(source, scope)
    work = Path(tempfile.mkdtemp(prefix="aep-oidc-login-snapshot-")).resolve()
    work.chmod(0o700)
    root = work / "project"
    root.mkdir(mode=0o700)
    manifest = []
    succeeded = False
    try:
        for path in listed:
            raw, mode_bits = reader.candidate_file(source, path)
            destination = root / path.relative_to(scope)
            destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            destination.write_bytes(raw)
            destination.chmod(mode_bits)
            manifest.append(
                {
                    "path": path.as_posix(),
                    "relative": path.relative_to(scope).as_posix(),
                    "sha256": digest(raw),
                    "mode": mode_bits,
                }
            )
        config, config_mode = reader.candidate_file(source, Path(".markdownlint.json"))
        need(
            digest(config) == value["outer_markdownlint_config"]["sha256"],
            "outer-markdownlint-config-drift",
        )
        committed = subprocess.run(
            ["git", "show", "HEAD:.markdownlint.json"], cwd=source, capture_output=True, check=True
        ).stdout
        need(committed == config, "outer-markdownlint-config-uncommitted")
        (work / "outer-markdownlint.json").write_bytes(config)
        (work / "outer-markdownlint.json").chmod(0o600)

        def unchanged():
            need(reader.candidate_files(source, scope) == listed, "candidate-inventory-drift")
            for row, path in zip(manifest, listed, strict=True):
                raw, bits = reader.candidate_file(source, path)
                need(
                    digest(raw) == row["sha256"] and bits == row["mode"], "candidate-content-drift"
                )
            need(
                reader.candidate_file(source, Path(".markdownlint.json")) == (config, config_mode),
                "outer-config-drift",
            )

        unchanged()
        diagnostics.identity = {
            "files": len(manifest),
            "source_manifest_sha256": digest(json.dumps(manifest, sort_keys=True).encode()),
            "application_lock_sha256": digest((root / "uv.lock").read_bytes()),
            "deployment_lock_sha256": digest((root / "deployment/uv.lock").read_bytes()),
            "outer_markdownlint_config_sha256": digest(config),
            "instance_sha256": digest(os.fsencode(work)),
            "support_directory": str(work),
            "support_directory_identity": list(directory_identity(work)),
        }
        diagnostics.record("login-candidate-frozen", 0, category="snapshot-frozen")
        diagnostics.snapshot_root = root
        bind_inherited_loaders(_BASE, root)
        need(inventory(root) == value, "inventory-snapshot-drift")
        need(
            digest((root / "tools/oidc-profile-validation/check.py").read_bytes())
            == _BASE_SOURCE_SHA256,
            "inherited-driver-snapshot-drift",
        )
        collection(root, value)
        _BASE.command(
            root,
            "login-frozen-python-environment",
            ["uv", "sync", "--frozen", "--python", "3.12", "--group", "dev"],
            diagnostics,
            work,
        )
        for group in LEAVES if mode in {"components", "implementation", "all"} else (mode,):
            component(root, group, diagnostics, work, value)
        if mode in {"implementation", "all"}:
            # The original callable runs every inherited gate and all original33
            # runtime cases, including its complete image and resource cleanup.
            _BASE.validate(root, "all", manifest, diagnostics, work)
            full_runtime(root, manifest, diagnostics, work)
        if mode == "all":
            documents(root, diagnostics, work, value)
        unchanged()
        _BASE.verify_snapshot(root, manifest)
        diagnostics.record("login-source-stability", 0, category="candidate-unchanged")
        succeeded = True
    finally:
        if _BASE._CANCEL_REQUESTED:
            _BASE.retain_cancellation_lease(work, diagnostics)
        elif succeeded:
            shutil.rmtree(work)
            need(not work.exists(), "snapshot-cleanup-unverified")
            diagnostics.record("login-snapshot-cleanup", 0, category="cleanup-passed")
        else:
            diagnostics.record(
                "login-snapshot-retained", 0, category="failure-custody-retained-awaiting-owner"
            )


def main():
    global _BASE, _INVENTORY
    sys.dont_write_bytecode = True
    if len(sys.argv) == 2 and sys.argv[1] == "_collect":
        return pytest_entry(None, collect_only=True)
    if len(sys.argv) == 3 and sys.argv[1] == "_pytest" and sys.argv[2] in {*LEAVES, "runtime"}:
        return pytest_entry(sys.argv[2])
    if len(sys.argv) == 2 and sys.argv[1] == "_docs":
        return docs_entry()
    need(len(sys.argv) == 2 and sys.argv[1] in PUBLIC, "usage-check-mode")
    os.umask(0o077)
    with Diagnostics() as diagnostics:
        try:
            _INVENTORY = inventory(PROJECT)
            diagnostics.case_ids = set(expected_cases(_INVENTORY, [*LEAVES, "runtime"]))
            _BASE = load(
                PROJECT, "tools/oidc-profile-validation/check.py", "login_inherited_driver"
            )
        except (Exception, KeyboardInterrupt):
            diagnostics.record("login-preflight", 1, category="driver-preflight-failed")
            return 1
        install_command_observer(_BASE, diagnostics)
        with _BASE.cancellation_signals():
            try:
                snapshot(sys.argv[1], diagnostics, _INVENTORY)
            except (Exception, KeyboardInterrupt) as error:
                category = (
                    error.args[0]
                    if isinstance(error, DriverError)
                    else "cancelled"
                    if isinstance(error, KeyboardInterrupt)
                    else "driver-failed"
                )
                diagnostics.record("login-driver", 1, category=category)
                return 130 if _BASE._CANCEL_REQUESTED else 1
        diagnostics.record(
            "login-" + sys.argv[1] + "-conformance", 0, category="conformance-passed"
        )
        return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (Exception, KeyboardInterrupt) as error:
        # Never print exception text, locals, provider material or raw output.
        print(
            json.dumps(
                {
                    "status": "failed",
                    "category": "driver-preflight-failed",
                    "exception": type(error).__name__
                    if type(error)
                    in {OSError, ValueError, TypeError, DriverError, KeyboardInterrupt}
                    else "UnexpectedError",
                }
            )
        )
        raise SystemExit(1) from None
