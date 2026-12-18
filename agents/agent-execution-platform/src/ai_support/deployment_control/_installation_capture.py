"""Private fixed capture primitives; concrete owners retain protocols and effects."""

import os
import sysconfig
import time
from pathlib import Path

from ai_support.contracts import strict_json
from ai_support.migration_artifacts import describe_migration_wheel

from .installation_domain_profiles import domain_profile


def write_capture(root, captured, end, cancel_event, *, domain):
    profile = domain_profile(domain)
    if captured.domain != profile.domain:
        raise ValueError("installation_capture_domain")
    manifest = strict_json(captured.manifest, max_bytes=2 * 1024**2)
    if captured.manifest != describe_migration_wheel(
        captured.wheel, manifest["wheel"]["artifact_id"], domain
    ):
        raise ValueError("installation_capture_manifest")
    package = root / "package"
    package.mkdir(mode=0o700)
    for relative, raw in captured.wheel.files:
        if end <= time.monotonic() or cancel_event.is_set():
            raise ValueError("installation_capture_cancelled")
        parts = relative.split("/")
        if parts[0] != "ai_support" or any(p in {"", ".", ".."} for p in parts) or "\\" in relative:
            raise ValueError("installation_capture_path")
        destination = package / relative
        destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor = os.open(
            destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o400
        )
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(raw)
    libraries = sorted(
        {str(Path(sysconfig.get_path(key)).resolve(strict=True)) for key in ("purelib", "platlib")}
    )
    return manifest, libraries


# Concrete bootstraps prepend their fixed REQUEST_FIELDS and append a fixed
# operation. No caller supplies executable code, imports or an operation name.
CAPTURE_BOOTSTRAP = r"""
import hashlib, json, os, pathlib, stat, sys, time

def fail():
    raise ValueError("migration_description_refused")

def pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            fail()
        result[key] = value
    return result

def digest(raw):
    return hashlib.sha256(raw).hexdigest()

if not sys.flags.isolated or not sys.flags.dont_write_bytecode or not sys.flags.no_site:
    fail()
with os.fdopen(int(sys.argv[1]), "rb") as stream:
    request = json.loads(stream.read(2 * 1024**2 + 65537), object_pairs_hook=pairs)
if set(request) != REQUEST_FIELDS or time.monotonic() >= request["end"]:
    fail()
if any(name == "ai_support" or name.startswith("ai_support.") for name in sys.modules):
    fail()
manifest = request["manifest"]
root = pathlib.Path.cwd() / "package"
expected = {row["path"]: row for row in manifest["files"]}
actual = {}
for directory, directories, names in os.walk(root, followlinks=False):
    for name in directories:
        if not stat.S_ISDIR((pathlib.Path(directory) / name).lstat().st_mode):
            fail()
    for name in names:
        path = pathlib.Path(directory) / name
        relative = path.relative_to(root).as_posix()
        info = path.lstat()
        if relative not in expected or not stat.S_ISREG(info.st_mode) or info.st_mode & 0o222:
            fail()
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            raw = stream.read(8 * 1024**2 + 1)
        record = {"path": relative, "bytes": len(raw), "sha256": digest(raw)}
        if record != expected[relative]:
            fail()
        actual[relative] = record
if set(actual) != set(expected) or time.monotonic() >= request["end"]:
    fail()
libraries = request["libraries"]
if type(libraries) is not list or not 1 <= len(libraries) <= 2:
    fail()
for location in libraries:
    path = pathlib.Path(location)
    if not path.is_absolute() or not path.is_dir() or path.resolve() != path:
        fail()
sys.path[:] = [str(root), *sys.path, *libraries]
"""
