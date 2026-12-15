"""Fixed GitHub App/installation/tree/blob transport, unmounted and unprivileged.

Local observations cannot authenticate configuration, independent denial evidence
or a current content grant. No token response is retained in a result.
"""

from __future__ import annotations

import asyncio
import hashlib
from contextlib import suppress
from datetime import UTC, datetime
from urllib.parse import quote

import httpx
import jwt

from ai_support.contracts import canonical_json, strict_json

from .github_records import (
    API_ORIGIN,
    API_VERSION,
    MAX_METADATA,
    MAX_RETAINED,
    PERMISSIONS,
    GitHubPreparationError,
    GitHubReadResult,
    GitHubVerificationOriginal,
    correspondence,
    denial_correspondence,
    digest,
    integer,
    path_segments,
    permissions,
    require,
    segment,
    sha,
    timestamp,
    utc_seconds,
)


async def _finish(task):
    cancelled = None
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError as error:
            if cancelled is None:
                cancelled = error
        except BaseException:
            if not task.done():
                raise
    if cancelled is not None:
        if not task.cancelled():
            task.exception()
        raise cancelled
    return task.result()


class _GitHubHTTP:
    __slots__ = ("_owner", "_client", "_calls", "_active", "_shutdown", "_secrets", "_retained")

    def __init__(self, owner):
        self._owner = owner
        self._client = httpx.AsyncClient(
            verify=True,
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(3.0),
            limits=httpx.Limits(max_connections=1, max_keepalive_connections=0),
        )
        self._calls = 0
        self._active = None
        self._shutdown = None
        self._secrets = []
        self._retained = 0

    def __repr__(self):
        return "<GitHubHTTP redacted>"

    def __reduce_ex__(self, protocol):
        raise TypeError("GitHub transport cannot be serialized")

    def _safe(self, raw, value=None):
        require(not any(secret and secret in raw for secret in self._secrets))
        if value is not None:
            pending = [value]
            while pending:
                item = pending.pop()
                if type(item) is dict:
                    require(
                        not any(
                            key.lower()
                            in {
                                "access_token",
                                "token",
                                "private_key",
                                "authorization",
                                "client_secret",
                                "jwt",
                            }
                            for key in item
                        )
                    )
                    pending.extend(item.values())
                elif type(item) is list:
                    pending.extend(item)
                elif type(item) is str:
                    encoded = item.encode("utf-8")
                    require(not any(secret and secret in encoded for secret in self._secrets))

    async def _exchange(self, method, path, token, *, body, limit, raw_body, expected, retain):
        self._owner._bound()
        async with asyncio.timeout(self._owner._deadline.remaining()):
            async with self._client.stream(
                method,
                API_ORIGIN + path,
                headers={
                    "Authorization": "Bearer " + token,
                    "Accept": "application/vnd.github.raw+json"
                    if raw_body
                    else "application/vnd.github+json",
                    "Accept-Encoding": "identity",
                    "X-GitHub-Api-Version": API_VERSION,
                    "User-Agent": "aep-github-preparation/1",
                    "Content-Type": "application/json",
                },
                content=body,
            ) as response:
                require(response.status_code == expected)
                require(response.headers.get("content-encoding", "identity") == "identity")
                require("link" not in response.headers)
                require("set-cookie" not in response.headers)
                length = response.headers.get("content-length")
                if length is not None:
                    require(length.isascii() and length.isdecimal() and int(length) <= limit)
                chunks = bytearray()
                async for chunk in response.aiter_bytes():
                    require(len(chunks) + len(chunk) <= limit)
                    chunks.extend(chunk)
                raw = bytes(chunks)
                if length is not None:
                    require(len(raw) == int(length))
                self._owner._bound()
                if raw_body:
                    self._safe(raw)
                    return raw, None
                value = strict_json(raw, max_bytes=limit)
                require(type(value) is dict)
                if retain:
                    self._safe(raw, value)
                    self._retained += len(raw)
                    require(self._retained <= MAX_RETAINED)
                return raw, value

    async def request(
        self,
        method,
        path,
        token,
        *,
        body=None,
        limit=MAX_METADATA,
        raw_body=False,
        expected=200,
        retain=True,
    ):
        # This helper is private to the finite sequence below; no caller-supplied
        # transport, URL, header, token result or retry policy is accepted.
        require(self._shutdown is None and self._active is None and self._calls < 24)
        require(path.startswith("/") and not path.startswith("//") and "#" not in path)
        self._calls += 1
        task = asyncio.create_task(
            self._exchange(
                method,
                path,
                token,
                body=body,
                limit=limit,
                raw_body=raw_body,
                expected=expected,
                retain=retain,
            )
        )
        self._active = task
        try:
            return await asyncio.shield(task)
        except BaseException as error:
            if not task.done():
                task.cancel()
            with suppress(BaseException):
                await _finish(task)
            if isinstance(error, asyncio.CancelledError):
                raise
            raise GitHubPreparationError("github_transport_refused") from None
        finally:
            self._active = None

    async def _close(self):
        if self._active is not None:
            if not self._active.done():
                self._active.cancel()
            with suppress(BaseException):
                await _finish(self._active)
        await self._client.aclose()
        self._secrets.clear()

    async def close(self):
        if self._shutdown is None:
            self._shutdown = asyncio.create_task(self._close())
        await _finish(self._shutdown)


def _repo(value, expected):
    require(type(value) is dict and type(value.get("owner")) is dict)
    for actual, wanted in (
        (value.get("id"), expected["id"]),
        (value["owner"].get("id"), expected["owner_id"]),
    ):
        integer(actual)
        require(actual == wanted)
    require(value.get("private") is expected["private"])
    require(
        value.get("name") == expected["name"]
        and value["owner"].get("login") == expected["owner_login"]
    )


def _route(repository):
    return (
        "/repos/"
        + quote(repository["owner_login"], safe="")
        + "/"
        + quote(repository["name"], safe="")
    )


def _tree(value, tree_sha, selected, terminal):
    require(value.get("sha") == tree_sha and value.get("truncated") is False)
    entries = value.get("tree")
    require(type(entries) is list and len(entries) <= 4096)
    names, found = set(), None
    for entry in entries:
        require(type(entry) is dict)
        name = segment(entry.get("path"))
        require(name not in names)
        names.add(name)
        digest(entry.get("sha"), 40)
        mode, kind = entry.get("mode"), entry.get("type")
        require((mode, kind) in {("040000", "tree"), ("100644", "blob"), ("100755", "blob")})
        if "size" in entry:
            integer(entry["size"], minimum=0)
        if name == selected:
            require((kind == "blob") if terminal else (mode == "040000" and kind == "tree"))
            found = entry["sha"]
    require(found is not None)
    return found


async def _read(owner, material, denial_sha256):
    """The one fixed provider sequence after inert evidence correspondence."""
    scope = owner.scope.document
    owner._bound()
    require(material._value is not None and material._pem is not None)
    started = datetime.now(UTC)
    http = _GitHubHTTP(owner)
    app_token = installation_token = None
    try:
        app_token = jwt.encode(
            {
                "iat": int(started.timestamp()) - 60,
                "exp": int(min(started.timestamp() + 540, owner._deadline.end.timestamp())),
                "iss": scope["app_client_id"],
            },
            material._value,
            algorithm="RS256",
        )
        http._secrets.extend((app_token.encode("ascii"), material._pem))
        app_raw, app = await http.request("GET", "/app", app_token)
        integer(app.get("id"))
        require(app["id"] == scope["app_id"] and app.get("client_id") == scope["app_client_id"])
        installation_path = "/app/installations/" + str(scope["installation_id"])
        install_raw, installation = await http.request("GET", installation_path, app_token)
        integer(installation.get("id"))
        integer(installation.get("app_id"))
        account = installation.get("account")
        require(type(account) is dict)
        integer(account.get("id"))
        require(
            installation["id"] == scope["installation_id"]
            and installation["app_id"] == scope["app_id"]
            and account["id"] == scope["account_id"]
            and account.get("type") == scope["account_type"]
        )
        require("suspended_at" in installation and installation["suspended_at"] is None)
        permissions(installation.get("permissions"))
        minted_raw, minted = await http.request(
            "POST",
            installation_path + "/access_tokens",
            app_token,
            body=canonical_json(
                {"repository_ids": [scope["repository"]["id"]], "permissions": PERMISSIONS}
            ),
            expected=201,
            retain=False,
        )
        installation_token = minted.get("token")
        require(
            type(installation_token) is str
            and 1 <= len(installation_token) <= 16_384
            and all(32 < ord(char) < 127 for char in installation_token)
        )
        permissions(minted.get("permissions"))
        token_expires = timestamp(minted.get("expires_at"))
        require(token_expires > datetime.now(UTC))
        owner._deadline.end = min(owner._deadline.end, token_expires)
        http._secrets.append(installation_token.encode("ascii"))
        del minted_raw
        minted = None
        list_raw, listing = await http.request(
            "GET", "/installation/repositories?per_page=100", installation_token
        )
        integer(listing.get("total_count"))
        repositories = listing.get("repositories")
        require(
            listing["total_count"] == 1 and type(repositories) is list and len(repositories) == 1
        )
        _repo(repositories[0], scope["repository"])
        route = _route(scope["repository"])
        repo_raw, repository = await http.request("GET", route, installation_token)
        _repo(repository, scope["repository"])
        denial_raw, _ = await http.request(
            "GET", _route(scope["denial_repository"]), installation_token, expected=404
        )
        obj = scope["object"]
        commit_raw, commit = await http.request(
            "GET", route + "/git/commits/" + obj["commit_sha1"], installation_token
        )
        require(commit.get("sha") == obj["commit_sha1"] and type(commit.get("tree")) is dict)
        tree_sha = digest(commit["tree"].get("sha"), 40)
        trees = []
        parts = path_segments(obj["path"])
        for index, part in enumerate(parts):
            tree_raw, tree = await http.request(
                "GET", route + "/git/trees/" + tree_sha, installation_token
            )
            trees.append(tree_raw)
            tree_sha = _tree(tree, tree_sha, part, index == len(parts) - 1)
        require(tree_sha == obj["blob_sha1"])
        payload, _ = await http.request(
            "GET",
            route + "/git/blobs/" + obj["blob_sha1"],
            installation_token,
            raw_body=True,
            limit=obj["maximum_bytes"],
            retain=False,
        )
        require(1 <= len(payload) <= obj["maximum_bytes"] and b"\x00" not in payload)
        payload.decode("utf-8", errors="strict")
        require(sha(payload) == obj["payload_sha256"])
        require(
            hashlib.sha1(
                b"blob " + str(len(payload)).encode("ascii") + b"\x00" + payload
            ).hexdigest()
            == obj["blob_sha1"]
        )
        owner._bound()
        completed = datetime.now(UTC)
        require(completed < token_expires)
        value = {
            "schema_version": 1,
            "kind": "github-app-verification-observation",
            "scope_sha256": owner.scope.sha256,
            "custody_intent_sha256": owner.intent.sha256,
            "staged_credential_sha256": owner._staged.sha256,
            "started_at": utc_seconds(started),
            "completed_at": utc_seconds(completed),
            "token_expires_at": utc_seconds(token_expires),
            "observed_app_id": app["id"],
            "observed_app_client_id": app["client_id"],
            "observed_installation_id": installation["id"],
            "observed_account_id": account["id"],
            "observed_account_type": account["type"],
            "observed_repository_id": repository["id"],
            "observed_repository_owner_id": repository["owner"]["id"],
            "observed_repository_private": repository["private"],
            "observed_repository_ids": [repositories[0]["id"]],
            "observed_permissions": dict(installation["permissions"]),
            "denial_repository_id": scope["denial_repository"]["id"],
            "denial_http_status": 404,
            "denial_evidence_sha256": digest(denial_sha256),
            "app_response_sha256": sha(app_raw),
            "installation_response_sha256": sha(install_raw),
            "repository_list_response_sha256": sha(list_raw),
            "repository_response_sha256": sha(repo_raw),
            "commit_response_sha256": sha(commit_raw),
            "tree_response_sha256s": [sha(raw) for raw in trees],
            "commit_sha1": commit["sha"],
            "path": obj["path"],
            "blob_sha1": tree_sha,
            "payload_sha256": sha(payload),
            "payload_bytes": len(payload),
        }
        original = GitHubVerificationOriginal(canonical_json(value))
        correspondence(owner.scope, owner.intent, owner._staged, original)
        result = GitHubReadResult(
            original.raw,
            (app_raw, install_raw, list_raw, repo_raw, denial_raw, commit_raw, *trees),
            payload,
        )
        owner._bound()
        return result
    finally:
        await http.close()
        app_token = installation_token = None


async def _verify(owner, evidence):
    from .github_custody import _GitHubCustody

    try:
        require(type(owner) is _GitHubCustody and owner._operation is asyncio.current_task())
        owner._bound()
        require(owner._staged is not None)
        correspondence(owner.scope, owner.intent, owner._staged)
        denial_correspondence(owner.scope, evidence)
        owner._deadline.end = min(owner._deadline.end, timestamp(evidence.document["expires_at"]))
        async with owner.borrow() as material:
            result = await _read(owner, material, evidence.sha256)
        # Includes actual request/client cleanup and borrowed-material release.
        # A record that expires during those joins cannot produce a result.
        owner._bound()
        denial_correspondence(owner.scope, evidence)
        return result
    except asyncio.CancelledError:
        raise
    except Exception:
        raise GitHubPreparationError("github_verification_refused") from None
