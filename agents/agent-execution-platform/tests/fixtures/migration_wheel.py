"""Explicit synthetic wheel producer for archive controls, not installed proof."""

import base64
import csv
import hashlib
import io
import stat
import zipfile
from importlib.resources import files

from ai_support.db.migration_inventory import RESOURCE, application_inventory

DIST = "agent_execution_platform-0.0.1.dist-info"


def package_files():
    result = {
        "ai_support/__init__.py": b'"""Synthetic archive fixture."""\n',
        "ai_support/data/agent-runtime.uv.lock": b"version = 1\n",
        "ai_support/" + RESOURCE: files("ai_support").joinpath(RESOURCE).read_bytes(),
        "ai_support/data/human-access.json": files("ai_support")
        .joinpath("data/human-access.json")
        .read_bytes(),
    }
    for unit in application_inventory():
        for path in unit.source_paths:
            result[path] = b"# Synthetic, never executable migration proof.\n"
    return result


def wheel(contents=None, *, extra=(), purelib="true", tag="py3-none-any"):
    contents = dict(package_files() if contents is None else contents)
    contents[DIST + "/WHEEL"] = (
        f"Wheel-Version: 1.0\nRoot-Is-Purelib: {purelib}\nTag: {tag}\n".encode()
    )
    contents[DIST + "/METADATA"] = (
        b"Metadata-Version: 2.4\nName: agent-execution-platform\nVersion: 0.0.1\n"
    )
    record = io.StringIO()
    writer = csv.writer(record, lineterminator="\n")
    for path, raw in sorted(contents.items()):
        digest = base64.urlsafe_b64encode(hashlib.sha256(raw).digest()).rstrip(b"=").decode()
        writer.writerow([path, "sha256=" + digest, str(len(raw))])
    writer.writerow([DIST + "/RECORD", "", ""])
    contents[DIST + "/RECORD"] = record.getvalue().encode()
    target = io.BytesIO()
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, raw in sorted(contents.items()):
            info = zipfile.ZipInfo(path)
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(info, raw)
        for info, raw in extra:
            archive.writestr(info, raw)
    return target.getvalue()
