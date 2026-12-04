"""Bounded list inputs and opaque continuations tied to current authority."""

from __future__ import annotations

import hashlib
import re

from ai_support.contracts import canonical_json
from ai_support.domain import fail
from ai_support.security import seal, unseal


class Page:
    def __init__(self, request, secret, session, visible, collection, project=None):
        params = request.query_params
        if set(params) - {"limit", "cursor"} or any(
            len(params.getlist(key)) != 1 for key in params
        ):
            fail(400)
        raw_limit = params.get("limit", "50")
        if re.fullmatch(r"[0-9]{1,3}", raw_limit) is None:
            fail(400)
        self.limit = int(raw_limit)
        if not 1 <= self.limit <= 100:
            fail(400)
        self.secret = secret
        # Digest the full scope rather than truncating identifiers to fit the
        # public cursor bound. Grants are freshly resolved for every request.
        self.scope = hashlib.sha256(
            canonical_json(
                {
                    "tenant": session["tenant_id"],
                    "principal": session["principal_id"],
                    "collection": collection,
                    "project": project,
                    "revision": session["authorization_revision"],
                    "governance": session["governance_permissions"],
                    "permissions": session["project_permissions"],
                    "visible": sorted(visible),
                }
            )
        ).hexdigest()
        self.after = b""
        if "cursor" in params:
            cursor = params["cursor"]
            if not 1 <= len(cursor) <= 512:
                fail(400)
            try:
                value = unseal(secret, "list-page-v1", cursor)
                if (
                    not isinstance(value, dict)
                    or set(value) != {"scope", "after"}
                    or value["scope"] != self.scope
                    or not isinstance(value["after"], str)
                    or re.fullmatch(r"[0-9a-f]{64}", value["after"]) is None
                ):
                    fail(400)
                self.after = bytes.fromhex(value["after"])
            except (ValueError, TypeError, KeyError):
                fail(400)

    def response(self, rows):
        selected = rows[: self.limit]
        cursor = None
        if len(rows) > self.limit:
            cursor = seal(
                self.secret,
                "list-page-v1",
                {"scope": self.scope, "after": bytes(selected[-1][0]).hex()},
            )
        return {"items": [row[1] for row in selected], "next_cursor": cursor}
