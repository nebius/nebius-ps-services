"""Complete immutable workspace manifests and revision-pinned continuations."""

from __future__ import annotations

import hashlib
import re
import unicodedata

from ai_support.cloud_workspaces.upload_types import (
    MAX_MANIFEST_BYTES as MANIFEST_BYTES,
)
from ai_support.cloud_workspaces.upload_types import (
    MAX_MANIFEST_ENTRIES as MAX_ENTRIES,
)
from ai_support.contracts import canonical_json
from ai_support.domain import fail
from ai_support.security import seal, unseal

PATH_POLICY = "nfc-posix-relative-no-links-v1"
_DEVICE = re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", re.IGNORECASE)


def logical_path(value):
    """Reject unsafe or noncanonical paths; never silently rename an input."""
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= 1024
        or unicodedata.normalize("NFC", value) != value
        or "\\" in value
        or ":" in value
        or any(ord(c) < 32 or ord(c) == 127 for c in value)
    ):
        fail(422)
    parts = value.split("/")
    if any(
        part in ("", ".", "..") or part.endswith((".", " ")) or _DEVICE.fullmatch(part)
        for part in parts
    ):
        fail(422)
    return value


def checked_manifest(value, trusted):
    """Compare every entry with already-authorized server-owned file evidence.

    The caller owns schema validation, current source authorization, expiry,
    publication fencing, quota and the atomic head transition.
    """
    if (
        type(value["schema_version"]) is not int
        or value["schema_version"] != 1
        or value["path_policy"] != PATH_POLICY
        or type(value["total_bytes"]) is not int
        or len(value["entries"]) > MAX_ENTRIES
    ):
        fail(422)
    paths, total = set(), 0
    for entry in value["entries"]:
        path = logical_path(entry["logical_path"])
        folded = path.casefold()
        if folded in paths:
            fail(422)
        paths.add(folded)
        if type(entry["bytes"]) is not int or entry["bytes"] < 0:
            fail(422)
        source = trusted.get(entry["file_id"])
        if source is None:
            fail(404)
        if any(
            entry[field] != source[field]
            for field in ("artifact_id", "sha256", "bytes", "classification", "lineage_id")
        ):
            fail(422)
        total += entry["bytes"]
    # A regular file cannot simultaneously be a parent directory.
    if any(
        "/".join(path.split("/")[:i]) in paths
        for path in paths
        for i in range(1, len(path.split("/")))
    ):
        fail(422)
    if value["total_bytes"] != total:
        fail(422)
    content = canonical_json(value)
    if len(content) > MANIFEST_BYTES:
        fail(413)
    return content, hashlib.sha256(content).hexdigest()


class FilePage:
    """A signed cursor carries its immutable revision, not merely its hash."""

    def __init__(self, request, secret, session, visible, workspace, head):
        params = request.query_params
        if set(params) - {"limit", "cursor"} or any(
            len(params.getlist(key)) != 1 for key in params
        ):
            fail(400)
        raw = params.get("limit", "50")
        if re.fullmatch(r"[0-9]{1,3}", raw) is None or not 1 <= int(raw) <= 100:
            fail(400)
        self.limit, self.secret, self.revision, self.after = int(raw), secret, head, 0
        self.scope = hashlib.sha256(
            canonical_json(
                {
                    "tenant": session["tenant_id"],
                    "principal": session["principal_id"],
                    "workspace": workspace,
                    "permissions": session["project_permissions"],
                    "authorization_revision": session["authorization_revision"],
                    "governance": session["governance_permissions"],
                    "visible": sorted(visible),
                }
            )
        ).hexdigest()
        if "cursor" in params:
            cursor = params["cursor"]
            if not 1 <= len(cursor) <= 512:
                fail(400)
            try:
                value = unseal(secret, "workspace-files-v1", cursor)
                if (
                    not isinstance(value, dict)
                    or set(value) != {"scope", "revision", "after"}
                    or value["scope"] != self.scope
                    or not isinstance(value["revision"], str)
                    or re.fullmatch(r"[a-f0-9]{32}", value["revision"]) is None
                    or type(value["after"]) is not int
                    or not 1 <= value["after"] <= MAX_ENTRIES
                ):
                    fail(400)
                self.revision, self.after = value["revision"], value["after"]
            except (ValueError, KeyError, TypeError):
                fail(400)

    def response(self, files):
        selected = files[self.after : self.after + self.limit]
        next_index = self.after + len(selected)
        cursor = None
        if next_index < len(files):
            cursor = seal(
                self.secret,
                "workspace-files-v1",
                {
                    "scope": self.scope,
                    "revision": self.revision,
                    "after": next_index,
                },
            )
        return {"items": selected, "next_cursor": cursor}
