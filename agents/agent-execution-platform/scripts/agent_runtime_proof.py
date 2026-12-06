"""Private installed-wheel observations for smoke-wheel; no runtime admission."""

from __future__ import annotations

import base64
import configparser
import csv
import hashlib
import io
import json
import os
import re
import stat
import sys
import sysconfig
import tomllib
import urllib.parse
import urllib.request
from email.message import Message
from email.parser import BytesParser
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.tags import sys_tags
from packaging.utils import canonicalize_name, parse_wheel_filename
from packaging.version import Version

MAX_WHEEL = 128 * 1024 * 1024
MAX_TOTAL = 512 * 1024 * 1024
MAX_FILES = 100_000
NETWORK_PROFILE = "(version 1)(allow default)(deny network*)"

# The consumer also runs under sandbox-exec. Its OS canary precedes the Python
# hook, so the two independently checked controls cannot mask each other.
CONSUMER = r"""
import errno, importlib, importlib.metadata, json, os, pathlib, socket, subprocess, sys, sysconfig
with socket.socket() as probe:
    probe.settimeout(1)
    try:
        probe.connect(("127.0.0.1", 9))
    except OSError as error:
        if error.errno not in {errno.EPERM, errno.EACCES}:
            raise RuntimeError("consumer_os_network_denial_unproven") from None
    else:
        raise RuntimeError("consumer_os_network_denial_unproven")
def deny(event, args):
    if event.startswith("socket.") or event in {"subprocess.Popen", "os.system", "os.exec", "os.posix_spawn"}:
        raise PermissionError("agent_runtime_consumer_effect_denied")
sys.addaudithook(deny)
for action in (socket.socket, lambda: subprocess.Popen([sys.executable, "-c", "pass"])):
    try:
        action()
    except PermissionError:
        pass
    else:
        raise RuntimeError("consumer_effect_guard")
assert os.environ.get("OPENAI_AGENTS_DISABLE_TRACING") == "1"
prefix = pathlib.Path(sys.prefix).resolve()
origins = {}
for name in ("ai_support", "agents", "agents.models.openai_responses", "agents.sandbox", "openai", "pydantic", "mcp"):
    module = importlib.import_module(name)
    paths = list(getattr(module, "__path__", ()))
    if getattr(module, "__file__", None):
        paths.append(module.__file__)
    assert paths and all(pathlib.Path(p).resolve().is_relative_to(prefix) for p in paths)
    origins[name] = [str(pathlib.Path(p).resolve()) for p in paths]
import agents
agents.set_tracing_disabled(True)
distributions = []
for distribution in importlib.metadata.distributions():
    files = [p for p in distribution.files or () if str(p).endswith(".dist-info/METADATA")]
    assert len(files) == 1
    path = pathlib.Path(distribution.locate_file(files[0])).resolve()
    assert path.is_relative_to(prefix)
    distributions.append({"name": distribution.metadata["Name"], "version": distribution.version, "metadata_path": str(path)})
print(json.dumps({"prefix": str(prefix), "python": sys.version.split()[0], "implementation": sys.implementation.name,
    "abi": sysconfig.get_config_var("SOABI"), "platform": sysconfig.get_platform(),
    "paths": sysconfig.get_paths(), "executable": sys.executable, "origins": origins,
    "distributions": distributions, "python_network_and_child_execution_denied": True,
    "os_network_denial_observed": True, "tracing_disabled": True}, sort_keys=True))
"""


def sandbox_prefix() -> list[str]:
    """Fail explicitly when this local proof's OS containment is unavailable."""
    if sys.platform != "darwin" or not Path("/usr/bin/sandbox-exec").is_file():
        raise RuntimeError("agent_runtime_network_denial_unavailable: local proof not qualified")
    return ["/usr/bin/sandbox-exec", "-p", NETWORK_PROFILE]


def selected_requirements(raw: str) -> dict[str, tuple[str, frozenset[str]]]:
    """Read uv's derived requirements export, not a second resolution authority."""
    if len(raw.encode()) > 1024 * 1024:
        raise ValueError("agent_runtime_export")
    result: dict[str, tuple[str, frozenset[str]]] = {}
    for line in raw.replace("\\\n", " ").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = re.split(r"\s+--hash=", line)
        requirement = Requirement(parts[0])
        if requirement.url or requirement.extras:
            raise ValueError("agent_runtime_export")
        specs = list(requirement.specifier)
        if len(specs) != 1 or specs[0].operator != "==" or "*" in specs[0].version:
            raise ValueError("agent_runtime_export")
        hashes = frozenset(parts[1:])
        if not hashes or any(not re.fullmatch(r"sha256:[0-9a-f]{64}", h) for h in hashes):
            raise ValueError("agent_runtime_export")
        if requirement.marker and not requirement.marker.evaluate(default_environment()):
            continue
        name = canonicalize_name(requirement.name)
        if name in result or len(result) >= 256:
            raise ValueError("agent_runtime_export")
        result[name] = (specs[0].version, hashes)
    if result.get("openai-agents", (None,))[0] != "0.24.0":
        raise ValueError("agent_runtime_sdk_pin")
    return result


def selected_wheels(lock_bytes: bytes, expected: dict) -> dict[str, dict]:
    lock = tomllib.loads(lock_bytes.decode())
    tags = {tag: rank for rank, tag in enumerate(sys_tags())}
    result = {}
    for name, (version, hashes) in expected.items():
        rows = [p for p in lock["package"] if p["name"] == name and p.get("version") == version]
        if len(rows) != 1:
            raise ValueError("agent_runtime_lock_selection")
        candidates = []
        for wheel in rows[0].get("wheels", []):
            url = urllib.parse.urlsplit(wheel["url"])
            if (
                (url.scheme, url.netloc) != ("https", "files.pythonhosted.org")
                or url.query
                or url.fragment
            ):
                raise ValueError("agent_runtime_wheel_url")
            filename = PurePosixPath(url.path).name
            wheel_name, wheel_version, _, wheel_tags = parse_wheel_filename(filename)
            overlap = wheel_tags & tags.keys()
            if overlap and wheel_name == name and wheel_version == Version(version):
                if wheel["hash"] not in hashes or not 0 < wheel["size"] <= MAX_WHEEL:
                    raise ValueError("agent_runtime_wheel_pin")
                candidates.append((min(tags[tag] for tag in overlap), filename, wheel))
        if not candidates:
            raise ValueError("agent_runtime_wheel_missing")
        _, filename, wheel = min(candidates, key=lambda c: (c[0], c[1]))
        result[name] = {**wheel, "filename": filename, "version": version}
    if sum(row["size"] for row in result.values()) > MAX_TOTAL:
        raise ValueError("agent_runtime_wheel_budget")
    return result


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        raise ValueError("agent_runtime_wheel_redirect")


def retain_wheels(rows: dict, destination: Path) -> dict[str, Path]:
    destination.mkdir(mode=0o700)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    result = {}
    for name, row in rows.items():
        path = destination / row["filename"]
        with opener.open(row["url"], timeout=30) as response, path.open("xb") as output:
            count = 0
            digest = hashlib.sha256()
            while chunk := response.read(1024 * 1024):
                count += len(chunk)
                if count > row["size"]:
                    raise ValueError("agent_runtime_wheel_size")
                digest.update(chunk)
                output.write(chunk)
        if count != row["size"] or "sha256:" + digest.hexdigest() != row["hash"]:
            raise ValueError("agent_runtime_wheel_hash")
        result[name] = path
    return result


def _record(raw: bytes) -> dict[str, tuple[str, str]]:
    result: dict[str, tuple[str, str]] = {}
    for row in csv.reader(io.StringIO(raw.decode("utf-8"))):
        if len(row) != 3 or row[0] in result or len(result) >= MAX_FILES:
            raise ValueError("agent_runtime_record")
        result[row[0]] = (row[1], row[2])
    return result


def _check_hash(data: bytes, digest: str, size: str) -> None:
    algorithm, separator, encoded = digest.partition("=")
    if (
        separator != "="
        or algorithm not in {"sha256", "sha384", "sha512"}
        or size != str(len(data))
    ):
        raise ValueError("agent_runtime_record_hash")
    actual = base64.urlsafe_b64encode(hashlib.new(algorithm, data).digest()).rstrip(b"=").decode()
    if actual != encoded:
        raise ValueError("agent_runtime_record_hash")


def wheel_contents(path: Path) -> tuple[dict[str, bytes], str, Message]:
    if not path.is_file() or path.is_symlink() or path.stat().st_size > MAX_WHEEL:
        raise ValueError("agent_runtime_wheel_missing")
    with ZipFile(path) as archive:
        members = archive.infolist()
        if len(members) > MAX_FILES or sum(m.file_size for m in members) > MAX_TOTAL:
            raise ValueError("agent_runtime_wheel_budget")
        content = {}
        for member in members:
            name = member.filename
            parts = PurePosixPath(name).parts
            mode = member.external_attr >> 16
            if (
                not parts
                or name.startswith("/")
                or ".." in parts
                or "\\" in name
                or "\0" in name
                or (mode and stat.S_IFMT(mode) not in {0, stat.S_IFREG, stat.S_IFDIR})
            ):
                raise ValueError("agent_runtime_wheel_path")
            if member.is_dir():
                continue
            if name in content:
                raise ValueError("agent_runtime_wheel_path")
            content[name] = archive.read(member)
    roots = [
        name.removesuffix("/METADATA") for name in content if name.endswith(".dist-info/METADATA")
    ]
    if len(roots) != 1:
        raise ValueError("agent_runtime_wheel_metadata")
    root = roots[0]
    metadata = BytesParser().parsebytes(content[root + "/METADATA"])
    wheel = BytesParser().parsebytes(content[root + "/WHEEL"])
    if wheel["Wheel-Version"] != "1.0":
        raise ValueError("agent_runtime_wheel_version")
    record = _record(content[root + "/RECORD"])
    if set(record) != set(content):
        raise ValueError("agent_runtime_record_members")
    for name, data in content.items():
        if name == root + "/RECORD":
            if record[name] != ("", ""):
                raise ValueError("agent_runtime_record")
        else:
            _check_hash(data, *record[name])
    return content, root, metadata


class _EntryPoints(configparser.ConfigParser):
    def optionxform(self, optionstr: str) -> str:
        return optionstr


def _entrypoints(content: dict, root: str) -> dict[str, tuple[str, str]]:
    parser = _EntryPoints(interpolation=None, delimiters=("=",))
    parser.read_string(content.get(root + "/entry_points.txt", b"").decode())
    result = {}
    for section in ("console_scripts", "gui_scripts"):
        if not parser.has_section(section):
            continue
        for name, target in parser.items(section):
            match = re.fullmatch(
                r"([A-Za-z_][\w.]*)\s*:\s*([A-Za-z_][\w.]*)(?:\s*\[([^\]]*)\])?\s*", target
            )
            if not re.fullmatch(r"[A-Za-z0-9_.-]+", name) or name in result or not match:
                raise ValueError("agent_runtime_entrypoint")
            if match.group(3) is not None:
                # Standard entry-point extras are labels, not dependency selection.
                # uv parses but ignores them when generating the script wrapper.
                Requirement("entrypoint[" + match.group(3) + "]")
            result[name] = (match.group(1), match.group(2))
    return result


def _shebang(executable: str) -> str:
    # uv 0.13.12 uv-install-wheel::format_shebang / uv-shell::shlex. Only
    # reconstruct the exact non-relocatable POSIX form, never accept a prefix.
    if any(char in executable for char in "\0\r\n"):
        raise ValueError("agent_runtime_executable")
    if len(executable.encode()) + 3 > 127 or " " in executable:
        quoted = "'" + executable.replace("'", "'\"'\"'") + "'"
        return f"#!/bin/sh\n'''exec' {quoted} \"$0\" \"$@\"\n' '''\n"
    return f"#!{executable}\n"


def _script(module: str, function: str, executable: str) -> bytes:
    return (
        f"{_shebang(executable)}# -*- coding: utf-8 -*-\nimport sys\nfrom {module} import {function.split('.')[0]}\n"
        'if __name__ == "__main__":\n    if sys.argv[0].endswith("-script.pyw"):\n'
        '        sys.argv[0] = sys.argv[0][:-11]\n    elif sys.argv[0].endswith(".exe"):\n'
        f"        sys.argv[0] = sys.argv[0][:-4]\n    sys.exit({function}())\n"
    ).encode()


def environment_files(prefix: Path) -> dict[str, tuple[str, str]]:
    """Capture the existing uv-created bootstrap, without following its links."""
    result: dict[str, tuple[str, str]] = {}
    total = 0
    for directory, dirs, files in os.walk(prefix, followlinks=False):
        for name in [*dirs, *files]:
            path = Path(directory) / name
            if path.is_dir() and not path.is_symlink():
                continue
            if len(result) >= MAX_FILES:
                raise ValueError("agent_runtime_installed_budget")
            relative = path.relative_to(prefix).as_posix()
            if path.is_symlink():
                result[relative] = ("link", os.readlink(path))
            elif path.is_file():
                size = path.stat().st_size
                total += size
                if size > MAX_WHEEL or total > MAX_TOTAL:
                    raise ValueError("agent_runtime_installed_budget")
                with path.open("rb") as stream:
                    result[relative] = ("file", hashlib.file_digest(stream, "sha256").hexdigest())
            else:
                raise ValueError("agent_runtime_installed_path")
    return result


class InstallationMismatch(ValueError):
    def __init__(
        self, check: str, distribution: str, member: str, expected: bytes, observed: bytes
    ):
        super().__init__(check)
        self.details = {
            "check": check,
            "distribution": distribution[:128],
            "relative_file": member[:1024],
            "expected_sha256": hashlib.sha256(expected).hexdigest(),
            "expected_size": len(expected),
            "observed_sha256": hashlib.sha256(observed).hexdigest(),
            "observed_size": len(observed),
        }


def _local_wheel_url(data: bytes, path: Path) -> bool:
    try:
        document = json.loads(data)
        url = document["url"]
        if (
            type(url) is not str
            or document != {"url": url, "archive_info": {}}
            or data != json.dumps(document, separators=(",", ":"), ensure_ascii=False).encode()
            or not url.startswith("file:///")
            or any(ord(c) < 32 or ord(c) == 127 for c in url)
            or "?" in url
            or "#" in url
            or re.search(r"%(?![0-9a-fA-F]{2})", url)
        ):
            return False
        parsed = urllib.parse.urlsplit(url)
        decoded = urllib.parse.unquote_to_bytes(parsed.path)
        return (
            not any(byte < 32 or byte == 127 for byte in decoded)
            and parsed.scheme == "file"
            and not parsed.netloc
            and not parsed.query
            and not parsed.fragment
            and decoded == os.fsencode(path.resolve())
        )
    except (KeyError, TypeError, ValueError, UnicodeError):
        return False


def _owned_prefix(report: dict, owned_prefix: Path) -> Path:
    expected = owned_prefix.resolve()
    if not Path(report["prefix"]).is_absolute() or Path(report["prefix"]).resolve() != expected:
        raise ValueError("agent_runtime_owned_prefix")
    return expected


def observe_installation(report: dict, *, owned_prefix: Path) -> dict:
    """Retain bounded public-package facts before grading or environment cleanup."""
    prefix = _owned_prefix(report, owned_prefix)
    snapshot = environment_files(prefix)
    files: dict[str, dict] = {}
    for relative, (kind, identity) in snapshot.items():
        path = prefix / relative
        files[relative] = {
            "type": kind,
            "identity": identity,
            "size": path.lstat().st_size,
            "mode": stat.S_IMODE(path.lstat().st_mode),
        }
    metadata = {}
    total = 0
    for row in report["distributions"]:
        # Use only physically walked files below the owned prefix. Never follow
        # a report or RECORD path to discover diagnostic bytes.
        directory = Path(row["metadata_path"]).parent
        relative_dir = directory.relative_to(prefix)
        if ".." in relative_dir.parts or not directory.name.endswith(".dist-info"):
            raise ValueError("agent_runtime_diagnostic_origin")
        for filename in ("RECORD", "INSTALLER", "REQUESTED", "direct_url.json", "uv_cache.json"):
            relative = (relative_dir / filename).as_posix()
            if relative not in files:
                continue
            fact = files[relative]
            if fact["type"] != "file" or fact["size"] > (
                1024 * 1024 if filename == "RECORD" else 16384
            ):
                raise ValueError("agent_runtime_diagnostic_budget")
            data = (prefix / relative).read_bytes()
            if hashlib.sha256(data).hexdigest() != fact["identity"] or len(data) != fact["size"]:
                raise ValueError("agent_runtime_diagnostic_changed")
            total += len(data)
            if total > 16 * 1024 * 1024:
                raise ValueError("agent_runtime_diagnostic_budget")
            metadata[relative] = base64.b64encode(data).decode("ascii")
    result = {"files": files, "installer_metadata_base64": metadata}
    if len(json.dumps(result).encode()) > 32 * 1024 * 1024:
        raise ValueError("agent_runtime_diagnostic_budget")
    return result


def _check_environment_files(
    actual: dict, owned: set[str], bootstrap: dict, lock_metadata: tuple[int, int] | None
) -> None:
    # uv 0.13.12 Interpreter::lock creates this empty Unix file with mode 0666.
    # It is an installer control file, never an arbitrary unowned-file exemption.
    generated = set()
    if ".lock" in actual:
        if actual[".lock"] != ("file", hashlib.sha256(b"").hexdigest()) or lock_metadata != (
            0o666,
            0,
        ):
            raise ValueError("agent_runtime_environment_lock")
        generated.add(".lock")
    if set(actual) != owned | set(bootstrap) | generated or any(
        actual.get(name) != value for name, value in bootstrap.items()
    ):
        raise ValueError("agent_runtime_unowned_payload")


def verify_installation(
    report: dict,
    wheels: dict[str, Path],
    expected: dict,
    app_name: str,
    wheel_hashes: dict[str, str],
    bootstrap: dict | None = None,
    *,
    owned_prefix: Path,
) -> dict:
    prefix = _owned_prefix(report, owned_prefix)
    if (
        report["python"] != sys.version.split()[0]
        or report["platform"] != sysconfig.get_platform()
        or report["abi"] != sysconfig.get_config_var("SOABI")
    ):
        raise ValueError("agent_runtime_target")
    installed = {}
    for row in report["distributions"]:
        name = canonicalize_name(row["name"])
        if name in installed:
            raise ValueError("agent_runtime_distribution_duplicate")
        installed[name] = row
    if (
        set(installed) != set(wheels)
        or set(installed) != set(expected)
        or set(wheels) != set(wheel_hashes)
    ):
        raise ValueError("agent_runtime_distribution_set")
    metadata = {}
    payloads = 0
    owned_paths = set()
    for name, path in wheels.items():
        if not path.is_file() or path.is_symlink():
            raise ValueError("agent_runtime_wheel_missing")
        if (
            path.stat().st_size > MAX_WHEEL
            or hashlib.sha256(path.read_bytes()).hexdigest() != wheel_hashes[name]
        ):
            raise ValueError("agent_runtime_wheel_hash")
        content, root, package = wheel_contents(path)
        metadata[name] = package
        if (
            canonicalize_name(package["Name"]) != name
            or package["Version"] != expected[name]
            or installed[name]["version"] != expected[name]
        ):
            raise ValueError("agent_runtime_distribution_version")
        metadata_path = Path(installed[name]["metadata_path"])
        location = metadata_path.parent.parent
        if metadata_path.parent.name != root or not metadata_path.resolve().is_relative_to(prefix):
            raise ValueError("agent_runtime_distribution_origin")
        record_path = metadata_path.parent / "RECORD"
        record = _record(record_path.read_bytes())
        expected_paths = {}
        for member, data in content.items():
            parts = PurePosixPath(member).parts
            target = location / member
            if parts[0].endswith(".data"):
                if len(parts) < 3 or parts[1] not in {"purelib", "platlib", "scripts"}:
                    raise ValueError("agent_runtime_relocation")
                target = Path(report["paths"][parts[1]]) / Path(*parts[2:])
                if parts[1] == "scripts" and data.startswith((b"#!python\n", b"#!pythonw\n")):
                    data = _shebang(report["executable"]).encode() + data.split(b"\n", 1)[1]
            expected_paths[target.resolve()] = data
        extras = {
            (metadata_path.parent / "INSTALLER").resolve(): b"uv",
            (metadata_path.parent / "REQUESTED").resolve(): b"",
        }
        if name == app_name:
            # uv 0.13.12 local-wheel metadata. These bytes convey no authority:
            # the retained wheel hash and every archive payload are checked above.
            ctime = path.stat().st_ctime_ns
            for filename, document in {
                "uv_cache.json": {
                    "timestamp": {
                        "secs_since_epoch": ctime // 1_000_000_000,
                        "nanos_since_epoch": ctime % 1_000_000_000,
                    },
                    "commit": None,
                    "tags": None,
                    "env": {},
                    "directories": {},
                },
            }.items():
                extras[(metadata_path.parent / filename).resolve()] = json.dumps(
                    document, separators=(",", ":"), ensure_ascii=False
                ).encode()
        for script, (module, function) in _entrypoints(content, root).items():
            extras[(Path(report["paths"]["scripts"]) / script).resolve()] = _script(
                module, function, report["executable"]
            )
        observed = set()
        for member, (digest, size) in record.items():
            target = (location / member).resolve()
            if (
                target in observed
                or not target.is_relative_to(prefix)
                or not target.is_file()
                or (location / member).is_symlink()
            ):
                raise ValueError("agent_runtime_installed_path")
            observed.add(target)
            owned_paths.add(target.relative_to(prefix).as_posix())
            data = target.read_bytes()
            if target == record_path.resolve():
                if (digest, size) != ("", ""):
                    raise ValueError("agent_runtime_installed_record")
                continue
            _check_hash(data, digest, size)
            if target in expected_paths:
                if data != expected_paths[target]:
                    raise InstallationMismatch(
                        "agent_runtime_payload_changed", name, member, expected_paths[target], data
                    )
                payloads += 1
            elif target in extras:
                if data != extras[target]:
                    raise InstallationMismatch(
                        "agent_runtime_installer_file", name, member, extras[target], data
                    )
            elif (
                target == (metadata_path.parent / "direct_url.json").resolve() and name == app_name
            ):
                if not _local_wheel_url(data, path):
                    expected_url = json.dumps(
                        {"url": path.resolve().as_uri(), "archive_info": {}}, separators=(",", ":")
                    ).encode()
                    raise InstallationMismatch(
                        "agent_runtime_direct_url", name, member, expected_url, data
                    )
            else:
                raise ValueError("agent_runtime_unexpected_payload")
        if not expected_paths.keys() <= observed:
            raise ValueError("agent_runtime_payload_missing")
    pending = [(app_name, ""), (app_name, "agent-runtime")]
    visited = set()
    while pending:
        name, extra = pending.pop()
        if (name, extra) in visited:
            continue
        visited.add((name, extra))
        package = metadata[name]
        if extra and extra not in {
            canonicalize_name(x) for x in package.get_all("Provides-Extra", [])
        }:
            raise ValueError("agent_runtime_extra")
        for text in package.get_all("Requires-Dist", []):
            requirement = Requirement(text)
            if requirement.marker and not requirement.marker.evaluate(
                {**default_environment(), "extra": extra}
            ):
                continue
            child = canonicalize_name(requirement.name)
            if (
                requirement.url
                or child not in expected
                or Version(expected[child]) not in requirement.specifier
            ):
                raise ValueError("agent_runtime_requirement")
            pending.append((child, ""))
            pending.extend((child, canonicalize_name(e)) for e in requirement.extras)
    if {name for name, _ in visited} != set(expected):
        raise ValueError("agent_runtime_unreachable_distribution")
    actual_files = environment_files(prefix)
    lock_metadata = None
    if ".lock" in actual_files:
        lock_stat = (prefix / ".lock").lstat()
        lock_metadata = (stat.S_IMODE(lock_stat.st_mode), lock_stat.st_size)
    _check_environment_files(actual_files, owned_paths, bootstrap or {}, lock_metadata)
    return {
        "distributions": len(expected),
        "payload_files": payloads,
        "qualified_for_runtime": False,
    }
