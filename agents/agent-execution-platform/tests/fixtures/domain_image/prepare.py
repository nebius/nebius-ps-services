"""Prepare and resolve the one pinned, local Linux/arm64 domain test image.

Only ``prepare`` downloads public inputs and builds. Ordinary tests resolve the
already prepared input-bound tag to an immutable image ID and never pull/build.
This development fixture has no publication or production qualification path.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RECEIPTS = Path.home() / ".cache/aep-domain-fixture"
SOURCE_FILES = ("Dockerfile", "dependencies.json", "prepare.py")
LABEL = "aep.domain.fixture.inputs-sha256"
OWNER = "aep.domain.fixture.build-owner"
HASH = re.compile(r"[0-9a-f]{64}")
IMAGE = re.compile(r"sha256:[0-9a-f]{64}")


def inputs():
    captured = {name: (ROOT / name).read_bytes() for name in SOURCE_FILES}
    manifest = json.loads(captured["dependencies.json"])
    if manifest.get("schema") != "aep-domain-fixture-inputs-v1" or manifest.get("platform") != (
        "linux/arm64"
    ):
        raise ValueError("Unsupported domain fixture inputs")
    for name in ("builder_image", "runtime_image"):
        value = manifest[name]
        if not re.fullmatch(r"docker.io/library/[a-z]+@sha256:[0-9a-f]{64}", value):
            raise ValueError("Unpinned domain fixture base")
        declaration = f"ARG {name.upper()}={value}\n".encode()
        if declaration not in captured["Dockerfile"]:
            raise ValueError("Domain fixture base declarations differ")
    if not re.fullmatch(r"go\d+\.\d+\.\d+", manifest["go_version"]):
        raise ValueError("Unpinned Go toolchain")
    modules = manifest["modules"]
    if len(modules) != 2 or {row["name"] for row in modules} != {"minio", "mc"}:
        raise ValueError("Domain fixture module inventory differs")
    for row in modules:
        if (
            row["module"] != "github.com/minio/" + row["name"]
            or not re.fullmatch(r"v0\.0\.0-\d{14}-[0-9a-f]{12}", row["version"])
            or not re.fullmatch(r"h1:[A-Za-z0-9+/]{43}=", row["sum"])
        ):
            raise ValueError("Unpinned domain fixture module")
    packages = manifest["packages"]
    if not packages or len(packages) != len({row["name"] for row in packages}):
        raise ValueError("Invalid domain fixture package inventory")
    for row in packages:
        filename = package_filename(row)
        if (
            row["architecture"] not in {"all", "arm64"}
            or not HASH.fullmatch(row["sha256"])
            or type(row["size"]) is not int
            or not 0 < row["size"] <= 16 * 1024 * 1024
            or not row["url"].startswith("https://snapshot.debian.org/archive/")
            or urllib.parse.unquote(urllib.parse.urlsplit(row["url"]).path.rsplit("/", 1)[-1])
            != filename
        ):
            raise ValueError("Invalid domain fixture package identity")
    identity = hashlib.sha256(
        json.dumps(
            {name: hashlib.sha256(data).hexdigest() for name, data in captured.items()},
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    return captured, manifest, identity


def package_filename(row):
    name = row["name"] + "_" + row["version"] + "_" + row["architecture"] + ".deb"
    if not re.fullmatch(r"[A-Za-z0-9.+~_-]+\.deb", name):
        raise ValueError("Invalid domain fixture package filename")
    return name


def docker(*arguments, check=True, timeout=120):
    """Bind each operation to a local daemon; never turn fixture setup into cloud work."""
    environment = dict(os.environ)
    configured = environment.get("DOCKER_HOST")
    if not configured or environment.get("DOCKER_CONTEXT"):
        context = subprocess.run(
            ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
            check=True,
            capture_output=True,
            text=True,
            timeout=20,
        )
        configured = context.stdout.strip()
    target = urllib.parse.urlsplit(configured)
    try:
        local_socket = stat.S_ISSOCK(os.stat(target.path).st_mode)
    except OSError:
        local_socket = False
    if (
        target.scheme != "unix"
        or target.netloc
        or target.query
        or target.fragment
        or not Path(target.path).is_absolute()
        or not local_socket
    ):
        raise RuntimeError("Domain fixture requires a verified local Docker socket")
    environment.pop("DOCKER_HOST", None)
    environment.pop("DOCKER_CONTEXT", None)
    environment.pop("BUILDX_BUILDER", None)
    environment.pop("BUILDKIT_HOST", None)
    environment["DOCKER_BUILDKIT"] = "1"
    if arguments[0] == "build":
        arguments = ("build", "--builder", "default", *arguments[1:])
    try:
        result = subprocess.run(
            ["docker", "--host", configured, *arguments],
            env=environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError("Domain fixture Docker operation timed out: " + arguments[0]) from None
    if check and result.returncode:
        raise RuntimeError("Domain fixture Docker operation failed: " + arguments[0])
    return result


def inspected(reference, identity, *, missing_ok=False, owner=None):
    result = docker("image", "inspect", reference, check=False)
    if result.returncode:
        if missing_ok and "No such image" in result.stderr:
            return None
        raise RuntimeError("Domain fixture image is absent; run make prepare-domain-fixture")
    rows = json.loads(result.stdout)
    if len(rows) != 1:
        raise RuntimeError("Domain fixture image identity is ambiguous")
    row = rows[0]
    if (
        row.get("Os") != "linux"
        or row.get("Architecture") != "arm64"
        or not IMAGE.fullmatch(row.get("Id", ""))
        or row.get("Config", {}).get("Labels", {}).get(LABEL) != identity
        or not re.fullmatch(r"[0-9a-f]{32}", row.get("Config", {}).get("Labels", {}).get(OWNER, ""))
        or (owner is not None and row.get("Config", {}).get("Labels", {}).get(OWNER) != owner)
    ):
        raise RuntimeError("Domain fixture image does not match its source inputs")
    return row["Id"]


def receipt_path(identity, *, create=False):
    if not HASH.fullmatch(identity):
        raise ValueError("Invalid domain fixture receipt identity")
    if create:
        RECEIPTS.parent.mkdir(exist_ok=True)
        RECEIPTS.mkdir(mode=0o700, exist_ok=True)
    for folder in (RECEIPTS.parent, RECEIPTS):
        if not folder.exists() and not folder.is_symlink():
            continue
        observed = folder.lstat()
        if (
            not stat.S_ISDIR(observed.st_mode)
            or observed.st_uid != os.getuid()
            or observed.st_mode & (0o077 if folder == RECEIPTS else 0o022)
        ):
            raise RuntimeError("Unsafe domain fixture receipt directory")
    return RECEIPTS / (identity + ".json")


def read_receipt(identity, *, missing_ok=False):
    path = receipt_path(identity)
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        if missing_ok:
            return None
        raise RuntimeError(
            "Domain fixture receipt is absent; run make prepare-domain-fixture"
        ) from None
    except OSError:
        raise RuntimeError("Unsafe domain fixture receipt") from None
    with os.fdopen(descriptor, "rb") as stream:
        observed = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(observed.st_mode)
            or observed.st_uid != os.getuid()
            or stat.S_IMODE(observed.st_mode) != 0o600
            or observed.st_nlink != 1
            or observed.st_size > 4096
        ):
            raise RuntimeError("Unsafe domain fixture receipt")
        value = json.loads(stream.read(4097))
    if (
        type(value) is not dict
        or set(value) != {"schema", "inputs_sha256", "image_id", "owner"}
        or any(type(item) is not str for item in value.values())
        or value["schema"] != "aep-domain-fixture-receipt-v1"
        or value["inputs_sha256"] != identity
        or not IMAGE.fullmatch(value["image_id"])
        or not re.fullmatch(r"[0-9a-f]{32}", value["owner"])
    ):
        raise RuntimeError("Domain fixture receipt binding differs")
    return value


def write_receipt(identity, image, owner):
    path = receipt_path(identity, create=True)
    value = {
        "schema": "aep-domain-fixture-receipt-v1",
        "inputs_sha256": identity,
        "image_id": image,
        "owner": owner,
    }
    with tempfile.NamedTemporaryFile(dir=RECEIPTS, prefix=".receipt-", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write((json.dumps(value, sort_keys=True) + "\n").encode())
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def require_image():
    _, _, identity = inputs()
    receipt = read_receipt(identity)
    image = inspected("aep-domain-fixture:" + identity, identity, owner=receipt["owner"])
    if image != receipt["image_id"]:
        raise RuntimeError("Domain fixture tag differs from the prepared immutable image")
    if inputs()[2] != identity:
        raise RuntimeError("Domain fixture inputs changed during resolution")
    return image


class SnapshotRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, newurl):
        target = urllib.parse.urlsplit(newurl)
        if target.scheme != "https" or target.hostname != "snapshot.debian.org":
            raise RuntimeError("Domain fixture download left the pinned source")
        return super().redirect_request(request, fp, code, message, headers, newurl)


def download(row, destination):
    opener = urllib.request.build_opener(SnapshotRedirects())
    with opener.open(row["url"], timeout=60) as response:
        target = urllib.parse.urlsplit(response.url)
        if target.scheme != "https" or target.hostname != "snapshot.debian.org":
            raise RuntimeError("Domain fixture download left the pinned source")
        data = response.read(row["size"] + 1)
    if len(data) != row["size"] or hashlib.sha256(data).hexdigest() != row["sha256"]:
        raise RuntimeError("Domain fixture package bytes differ from the lock")
    destination.write_bytes(data)


def verify_binaries(image, manifest, owner):
    name = "aep-domain-image-probe-" + owner
    try:
        result = docker(
            "run",
            "--rm",
            "--name",
            name,
            "--label",
            OWNER + "=" + owner,
            "--pull=never",
            "--network=none",
            "--memory=128m",
            "--cpus=0.5",
            "--pids-limit=64",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            image,
            "sh",
            "-ec",
            "pgbouncer --version; socat -V; minio --version; mc --version; "
            "cat /usr/local/share/aep-domain-fixture/build-info.txt; "
            "dpkg-query -W -f='${Package}=${Version}\\n'",
        )
        text = result.stdout + result.stderr
        if "PgBouncer 1.18.0" not in text or "socat version 1.7.4.4" not in text:
            raise RuntimeError("Domain fixture runtime versions differ")
        for row in manifest["modules"]:
            if "/go/bin/" + row["name"] + ": " + manifest["go_version"] + "\n" not in text:
                raise RuntimeError("Domain fixture binary toolchains differ")
            if "\tmod\t" + row["module"] + "\t" + row["version"] + "\t" + row["sum"] not in text:
                raise RuntimeError("Domain fixture binary module identity differs")
        installed = set(text.splitlines())
        for row in manifest["packages"]:
            if row["name"] + "=" + row["version"] not in installed:
                raise RuntimeError("Domain fixture installed package identity differs")
    finally:
        remaining = docker(
            "container", "inspect", "--format", "{{json .Config.Labels}}", name, check=False
        )
        if remaining.returncode == 0:
            if json.loads(remaining.stdout).get(OWNER) != owner:
                raise RuntimeError("Domain fixture probe cleanup ownership differs")
            docker("stop", "--time", "5", name, check=False)
            docker("container", "rm", name, check=False)
            absent = docker("container", "inspect", name, check=False)
            if absent.returncode == 0 or "No such" not in absent.stderr:
                raise RuntimeError("Domain fixture probe cleanup is unverified")


def prepare_snapshot(captured, manifest, identity):
    reference = "aep-domain-fixture:" + identity
    receipt = read_receipt(identity, missing_ok=True)
    owner = uuid.uuid4().hex
    if receipt is not None:
        image = inspected(reference, identity, missing_ok=True, owner=receipt["owner"])
        if image == receipt["image_id"]:
            verify_binaries(image, manifest, owner)
            return image
        if image is not None:
            raise RuntimeError("Domain fixture tag differs from the prepared immutable image")
    with tempfile.TemporaryDirectory(prefix="aep-domain-image-") as directory:
        context = Path(directory)
        for name in ("Dockerfile", "dependencies.json"):
            (context / name).write_bytes(captured[name])
        (context / "go-version").write_text(manifest["go_version"] + "\n")
        (context / "modules.txt").write_text(
            "".join(
                row["name"] + " " + row["module"] + "@" + row["version"] + " " + row["sum"] + "\n"
                for row in manifest["modules"]
            )
        )
        packages = context / "packages"
        packages.mkdir()
        for row in manifest["packages"]:
            download(row, packages / package_filename(row))
        (context / "packages.sha256").write_text(
            "".join(
                row["sha256"] + "  " + package_filename(row) + "\n" for row in manifest["packages"]
            )
        )
        iidfile = context / "image-id"
        docker(
            "build",
            "--platform=linux/arm64",
            "--pull=false",
            "--iidfile",
            str(iidfile),
            "--label",
            LABEL + "=" + identity,
            "--label",
            OWNER + "=" + owner,
            str(context),
            timeout=1800,
        )
        image = iidfile.read_text().strip()
        if not IMAGE.fullmatch(image) or inspected(image, identity, owner=owner) != image:
            raise RuntimeError("Domain fixture build identity differs")
        verify_binaries(image, manifest, owner)
        if inputs()[2] != identity:
            raise RuntimeError("Domain fixture inputs changed during preparation")
        docker("image", "tag", image, reference)
        write_receipt(identity, image, owner)
    return image


def prepare():
    captured, manifest, identity = inputs()
    lock = receipt_path(identity, create=True).with_suffix(".lock")
    descriptor = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "r+b") as stream:
        observed = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(observed.st_mode)
            or observed.st_uid != os.getuid()
            or stat.S_IMODE(observed.st_mode) != 0o600
            or observed.st_nlink != 1
        ):
            raise RuntimeError("Unsafe domain fixture preparation lock")
        fcntl.flock(stream, fcntl.LOCK_EX)
        if inputs()[2] != identity:
            raise RuntimeError("Domain fixture inputs changed before preparation")
        return prepare_snapshot(captured, manifest, identity)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "verify"))
    args = parser.parse_args()
    try:
        result = prepare() if args.action == "prepare" else require_image()
    except RuntimeError as exc:
        parser.exit(1, str(exc) + "\n")
    except (OSError, ValueError, KeyError, subprocess.SubprocessError, urllib.error.URLError):
        parser.exit(1, "Domain fixture input or preparation operation failed\n")
    print(json.dumps({"image_id": result, "inputs_sha256": inputs()[2], "platform": "linux/arm64"}))


if __name__ == "__main__":
    main()
