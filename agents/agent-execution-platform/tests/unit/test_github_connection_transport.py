"""Controlled protocol mechanics; no fixture authenticates current authority."""

import asyncio
import base64
import copy
import json
import os
import pickle
import secrets
from contextlib import suppress
from datetime import UTC, datetime, timedelta

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from tests.unit import test_login_credentials as login_fixtures
from tests.unit.test_github_connection_records import intent_document, scope_document

from ai_support.contracts import canonical_json
from ai_support.credential_connections import github_records as records
from ai_support.login_credentials import KubernetesCredentialResolver

custody = login_fixtures.custody
sut = login_fixtures.sut


def check(condition, message="controlled_protocol_mismatch"):
    if not condition:
        raise AssertionError(message)


class ControlledProvider:
    """Fixture responses only. Repr and call history contain no credentials."""

    def __init__(self, value, payload, key, service_token):
        self.scope, self.payload, self.key = value, payload, key
        self.service_token = service_token
        self.token = secrets.token_urlsafe(96)
        self.secret = None
        self.uid = secrets.token_hex(16)
        self.calls = []
        self.fault = None
        self.block_path = None
        self.block_method = None
        self.entered = self.unblock = None
        self.creations = self.deletions = self.mints = 0
        self.root_tree, self.child_tree = "1" * 40, "2" * 40

    def __repr__(self):
        return "<ControlledProvider redacted>"

    def _repository(self, denial=False):
        value = self.scope["denial_repository" if denial else "repository"]
        return {
            "id": value["id"],
            "name": value["name"],
            "private": value["private"],
            "owner": {"id": value["owner_id"], "login": value["owner_login"]},
        }

    def kube(self, request):
        check(request.headers.get("authorization") == "Bearer " + self.service_token)
        check(request.headers.get("accept-encoding") == "identity")
        method = request.method
        if method == "POST":
            self.creations += 1
            check(self.creations == 1)
            check(self.secret is None)
            body = json.loads(request.content)
            check(
                body["immutable"] is True
                and body["type"] == "Opaque"
                and set(body["data"]) == {"private_key"}
            )
            self.secret = copy.deepcopy(body)
            self.secret["metadata"]["uid"] = self.uid
            if self.fault == "post-foreign":
                self.secret["metadata"]["annotations"][
                    "agent-execution-platform.io/github-creation"
                ] = "another-creation"
                return httpx.Response(409, json={"kind": "Status", "status": "Failure"})
            if self.fault == "post-unknown":
                raise httpx.ReadError("controlled_ambiguous_creation")
            return httpx.Response(201, json=self.secret)
        if method == "GET":
            if self.secret is None:
                return httpx.Response(404, json={"kind": "Status", "status": "Failure"})
            value = copy.deepcopy(self.secret)
            if self.fault == "borrow-uid":
                value["metadata"]["uid"] = "other-uid"
            elif self.fault == "borrow-key":
                value["data"] = {"different": value["data"]["private_key"]}
            elif self.fault == "borrow-generation":
                value["metadata"]["annotations"][
                    "agent-execution-platform.io/github-generation"
                ] = "999"
            elif self.fault == "borrow-spki":
                key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
                replacement = key.private_bytes(
                    serialization.Encoding.PEM,
                    serialization.PrivateFormat.PKCS8,
                    serialization.NoEncryption(),
                )
                value["data"]["private_key"] = base64.b64encode(replacement).decode("ascii")
            return httpx.Response(200, json=value)
        if method == "DELETE":
            self.deletions += 1
            check(self.deletions == 1)
            body = json.loads(request.content)
            check(
                body
                == {"apiVersion": "v1", "kind": "DeleteOptions", "preconditions": {"uid": self.uid}}
            )
            if self.fault == "cleanup-rejected":
                return httpx.Response(403, json={"kind": "Status", "status": "Failure"})
            self.secret = None
            return httpx.Response(200, json={"kind": "Status", "status": "Success"})
        raise AssertionError("unexpected_kubernetes_request")

    def github(self, request):
        s = self.scope
        check(request.url.host == "api.github.com" and request.url.scheme == "https")
        check(request.headers.get("x-github-api-version") == records.API_VERSION)
        check(request.headers.get("accept-encoding") == "identity")
        check("cookie" not in request.headers and "proxy-authorization" not in request.headers)
        authorization = request.headers.get("authorization", "")
        path = request.url.path
        if path.startswith("/app"):
            check(authorization.startswith("Bearer "))
            try:
                claims = jwt.decode(
                    authorization[7:],
                    self.key.public_key(),
                    algorithms=["RS256"],
                    issuer=s["app_client_id"],
                )
                check(claims["exp"] - claims["iat"] <= 660)
            except Exception:
                raise AssertionError("app_jwt_refused") from None
        else:
            check(authorization == "Bearer " + self.token)
        if path == "/app":
            response = {"id": s["app_id"], "client_id": s["app_client_id"]}
            if self.fault == "app-id":
                response["id"] += 1
            if self.fault == "app-client":
                response["client_id"] = "other"
        elif path == f"/app/installations/{s['installation_id']}":
            response = {
                "id": s["installation_id"],
                "app_id": s["app_id"],
                "account": {"id": s["account_id"], "type": s["account_type"]},
                "permissions": dict(records.PERMISSIONS),
                "suspended_at": None,
            }
            if self.fault == "installation-id":
                response["id"] += 1
            if self.fault == "account-id":
                response["account"]["id"] += 1
            if self.fault == "account-type":
                response["account"]["type"] = "User"
            if self.fault == "install-permission":
                response["permissions"]["contents"] = "write"
            if self.fault == "suspended":
                response["suspended_at"] = "2026-01-01T00:00:00Z"
        elif path == f"/app/installations/{s['installation_id']}/access_tokens":
            check(request.method == "POST")
            check(
                json.loads(request.content)
                == {"repository_ids": [s["repository"]["id"]], "permissions": records.PERMISSIONS}
            )
            self.mints += 1
            check(self.mints == 1)
            if self.fault == "token-unknown":
                raise httpx.ReadError("controlled_ambiguous_token")
            response = {
                "token": self.token,
                "expires_at": records.utc_seconds(datetime.now(UTC) + timedelta(minutes=1)),
                "permissions": dict(records.PERMISSIONS),
            }
            if self.fault == "token-expired":
                response["expires_at"] = "2000-01-01T00:00:00Z"
            if self.fault == "token-large":
                response["token"] = self.token * 1000
            if self.fault == "token-permission":
                response["permissions"]["contents"] = "write"
            return httpx.Response(201, json=response)
        elif path == "/installation/repositories":
            response = {"total_count": 1, "repositories": [self._repository()]}
            if self.fault == "repository-list-extra":
                response["repositories"].append(self._repository(True))
            if self.fault == "repository-list-total":
                response["total_count"] = 2
            if self.fault == "repository-list-bool":
                response["total_count"] = True
            if self.fault == "continuation":
                return httpx.Response(
                    200,
                    json=response,
                    headers={
                        "Link": "<https://api.github.com/installation/repositories?page=2>; rel=next"
                    },
                )
        elif path == "/repos/fixture-owner/allowed":
            response = self._repository()
            if self.fault == "repository-id":
                response["id"] += 1
            if self.fault == "repository-owner":
                response["owner"]["id"] += 1
            if self.fault == "repository-private":
                response["private"] = True
        elif path == "/repos/fixture-owner/denied":
            return httpx.Response(
                403 if self.fault == "denial-403" else 200 if self.fault == "denial-200" else 404,
                json={"message": "Not Found"},
            )
        elif path == "/repos/fixture-owner/allowed/git/commits/" + s["object"]["commit_sha1"]:
            response = {"sha": s["object"]["commit_sha1"], "tree": {"sha": self.root_tree}}
            if self.fault == "commit":
                response["sha"] = "0" * 40
        elif path.startswith("/repos/fixture-owner/allowed/git/trees/"):
            check(not request.url.query)
            root = path.endswith(self.root_tree)
            entry = {
                "path": "docs" if root else "readme.md",
                "mode": "040000" if root else "100644",
                "type": "tree" if root else "blob",
                "sha": self.child_tree if root else s["object"]["blob_sha1"],
            }
            response = {
                "sha": self.root_tree if root else self.child_tree,
                "truncated": False,
                "tree": [entry],
            }
            if self.fault == "tree-truncated":
                response["truncated"] = True
            if self.fault == "tree-duplicate":
                response["tree"].append(copy.deepcopy(entry))
            if self.fault == "tree-symlink":
                entry.update(mode="120000", type="blob")
            if self.fault == "tree-submodule":
                entry.update(mode="160000", type="commit")
            if self.fault == "tree-mode":
                entry["mode"] = "100600"
            if self.fault == "tree-path":
                entry["path"] = "../readme.md"
            if self.fault == "tree-sha":
                entry["sha"] = "A" * 40
            if self.fault == "tree-large":
                response["tree"] = [entry] * 4097
        elif path == "/repos/fixture-owner/allowed/git/blobs/" + s["object"]["blob_sha1"]:
            check(request.headers.get("accept") == "application/vnd.github.raw+json")
            raw = self.payload
            if self.fault == "blob-sha":
                raw += b"x"
            if self.fault == "blob-nul":
                raw += b"\x00"
            if self.fault == "blob-utf8":
                raw += b"\xff"
            if self.fault == "blob-large":
                raw = b"x" * (s["object"]["maximum_bytes"] + 1)
            return httpx.Response(200, content=raw)
        else:
            raise AssertionError("unexpected_github_request")
        if self.fault == "secret-echo":
            response["token"] = self.token
        if self.fault == "redirect":
            return httpx.Response(302, headers={"Location": "https://different.invalid/"})
        if self.fault == "compression":
            return httpx.Response(
                200, content=b"uncompressed", headers={"Content-Encoding": "gzip"}
            )
        if self.fault == "metadata-large":
            return httpx.Response(200, content=b" " * (records.MAX_METADATA + 1))
        return httpx.Response(200, json=response)

    async def handle(self, request):
        self.calls.append((request.method, request.url.host, request.url.path))
        if self.block_path == request.url.path and self.block_method in (None, request.method):
            self.entered.set()
            await self.unblock.wait()
        return self.github(request) if request.url.host == "api.github.com" else self.kube(request)


class Inputs:
    def __init__(self, config, service_token):
        self.scope_value, self.payload = scope_document()
        self.scope = records.GitHubScope(canonical_json(self.scope_value))
        value = intent_document(self.scope_value)
        value["secret_ref"]["namespace_ref"] = config.namespace
        self.intent = records.GitHubCustodyIntent(canonical_json(value))
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.pem = self.key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        self.provider = ControlledProvider(self.scope_value, self.payload, self.key, service_token)
        self.config = config
        self.github_clients = []

    def __repr__(self):
        return "<GitHubInputs redacted>"


@pytest.fixture
def inputs(custody):
    value = Inputs(custody.config, custody.token)
    try:
        yield value
    finally:
        value.pem = value.key = None
        value.provider.key = value.provider.token = value.provider.service_token = None
        value.provider.secret = None
        for path in (value.config.token_file, value.config.ca_file):
            os.unlink(path)


def owner(inputs):
    from ai_support.credential_connections.github_custody import _GitHubCustody

    resolver = KubernetesCredentialResolver(
        inputs.config, transport=httpx.MockTransport(inputs.provider.handle)
    )
    now = datetime.now(UTC)
    return resolver, _GitHubCustody(
        resolver,
        native_deadline=now + timedelta(seconds=30),
        credential_valid_until=now + timedelta(minutes=1),
    )


def fixed_github_fixture(monkeypatch, inputs):
    original = httpx.AsyncClient

    def factory(*args, **kwargs):
        github = kwargs.get("transport") is None
        if github:
            check(
                kwargs["verify"] is True
                and kwargs["trust_env"] is False
                and kwargs["follow_redirects"] is False
            )
            kwargs["transport"] = httpx.MockTransport(inputs.provider.handle)
        client = original(*args, **kwargs)
        if github:
            inputs.github_clients.append(client)
        return client

    monkeypatch.setattr(httpx, "AsyncClient", factory)


def test_actual_resolver_stage_borrow_and_uid_cleanup(inputs):
    async def run():
        resolver, custody = owner(inputs)
        try:
            staged = await custody.stage(inputs.scope, inputs.intent, inputs.pem)
            records.correspondence(inputs.scope, inputs.intent, staged)
            check(inputs.provider.creations == 1)
            async with custody.borrow() as material:
                check(
                    material._value.public_key().public_numbers()
                    == inputs.key.public_key().public_numbers()
                )
                with pytest.raises(TypeError):
                    pickle.dumps(material)
                check("PRIVATE" not in repr(material))
            check(material._value is None and material._pem is None)
            with pytest.raises(TypeError):
                pickle.dumps(custody)
            await custody.close()
            await custody.close()
            check(inputs.provider.secret is None and inputs.provider.deletions == 1)
            with pytest.raises(records.GitHubPreparationError):
                async with custody.borrow():
                    pass
        finally:
            await custody.close()
            await resolver.close()

    asyncio.run(run())


@pytest.mark.parametrize(
    "variant", ["blank", "trailing", "concatenated", "encrypted", "weak", "large"]
)
def test_invalid_key_refused_before_creation(inputs, variant):
    raw = inputs.pem
    if variant == "blank":
        raw = b" \n\t"
    elif variant == "trailing":
        raw += b"not-a-key"
    elif variant == "concatenated":
        raw += raw
    elif variant == "encrypted":
        raw = inputs.key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(secrets.token_bytes(32)),
        )
    elif variant == "weak":
        key = rsa.generate_private_key(public_exponent=65537, key_size=1024)
        raw = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    else:
        raw = b" " * 65537

    async def run():
        resolver, custody = owner(inputs)
        try:
            with pytest.raises(records.GitHubPreparationError):
                await custody.stage(inputs.scope, inputs.intent, raw)
            check(inputs.provider.calls == [])
        finally:
            await custody.close()
            await resolver.close()

    asyncio.run(run())


@pytest.mark.parametrize("boundary", ["post", "delete", "absence"])
def test_repeated_cancellation_joins_single_cleanup(inputs, boundary):
    async def run():
        resolver, custody = owner(inputs)
        provider = inputs.provider
        collection = "/api/v1/namespaces/" + inputs.config.namespace + "/secrets"
        item = collection + "/" + inputs.intent.document["secret_ref"]["secret_name"]
        provider.entered, provider.unblock = asyncio.Event(), asyncio.Event()
        try:
            if boundary == "post":
                provider.block_path, provider.block_method = collection, "POST"
                task = asyncio.create_task(custody.stage(inputs.scope, inputs.intent, inputs.pem))
                await asyncio.wait_for(provider.entered.wait(), 2)
                provider.block_path = None
                task.cancel()
            else:
                await custody.stage(inputs.scope, inputs.intent, inputs.pem)
                provider.block_path = item
                provider.block_method = "DELETE" if boundary == "delete" else "GET"
                task = asyncio.create_task(custody.close())
                await asyncio.wait_for(provider.entered.wait(), 2)
                task.cancel()
                await asyncio.sleep(0)
                task.cancel()
                await asyncio.sleep(0)
                check(not task.done())
                provider.unblock.set()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, 2)
            check(provider.secret is None)
            check(provider.creations == provider.deletions == (0 if boundary == "post" else 1))
            check(custody._cleanup.done() and not custody._active)
        finally:
            provider.block_path = None
            provider.unblock.set()
            await custody.close()
            await resolver.close()

    asyncio.run(run())


def test_concurrent_close_joins_verification_before_deletion(inputs, monkeypatch):
    fixed_github_fixture(monkeypatch, inputs)

    async def run():
        resolver, custody = owner(inputs)
        provider = inputs.provider
        await custody.stage(inputs.scope, inputs.intent, inputs.pem)
        provider.block_path = "/app"
        provider.entered, provider.unblock = asyncio.Event(), asyncio.Event()
        task = asyncio.create_task(custody.verify(denial(inputs)))
        try:
            await asyncio.wait_for(provider.entered.wait(), 2)
            await asyncio.wait_for(custody.close(), 2)
            with pytest.raises(asyncio.CancelledError):
                await task
            check(provider.secret is None and provider.deletions == 1)
            check(not custody._active and custody._operation is None)
        finally:
            provider.unblock.set()
            await custody.close()
            await resolver.close()

    asyncio.run(run())


@pytest.mark.parametrize("boundary", ["expiry", "cancellation"])
def test_no_result_after_final_client_close_crosses_deadline_or_cancellation(
    inputs, monkeypatch, boundary
):
    original = httpx.AsyncClient

    async def run():
        entered, release = asyncio.Event(), asyncio.Event()

        def factory(*args, **kwargs):
            github = kwargs.get("transport") is None
            if github:
                kwargs["transport"] = httpx.MockTransport(inputs.provider.handle)
            client = original(*args, **kwargs)
            if github:
                close = client.aclose

                async def held_close():
                    entered.set()
                    await release.wait()
                    await close()

                client.aclose = held_close
                inputs.github_clients.append(client)
            return client

        monkeypatch.setattr(httpx, "AsyncClient", factory)
        resolver, custody = owner(inputs)
        await custody.stage(inputs.scope, inputs.intent, inputs.pem)
        task = asyncio.create_task(custody.verify(denial(inputs)))
        try:
            await asyncio.wait_for(entered.wait(), 2)
            check(inputs.provider.mints == 1)
            if boundary == "expiry":
                # Narrow only after the last actual response, avoiding a JWT
                # second-boundary refusal before reaching this race oracle.
                custody._deadline.end = datetime.now(UTC) + timedelta(milliseconds=50)
                remaining = (custody._deadline.end - datetime.now(UTC)).total_seconds()
                await asyncio.sleep(max(0, remaining) + 0.02)
            else:
                task.cancel()
                await asyncio.sleep(0)
                task.cancel()
                await asyncio.sleep(0)
                check(not task.done())
            release.set()
            with pytest.raises(
                records.GitHubPreparationError if boundary == "expiry" else asyncio.CancelledError
            ):
                await asyncio.wait_for(task, 2)
            check(inputs.provider.secret is None and inputs.provider.deletions == 1)
            check(all(client.is_closed for client in inputs.github_clients))
        finally:
            release.set()
            await custody.close()
            await resolver.close()

    asyncio.run(run())


def denial(inputs, **changes):
    now = datetime.now(UTC)
    value = {
        "schema_version": 1,
        "kind": "github-private-repository-denial-evidence",
        "evidence_id": inputs.scope_value["denial_evidence_ref"],
        "issuer_id": "independent-fixture-issuer",
        "app_id": inputs.scope_value["app_id"],
        "installation_id": inputs.scope_value["installation_id"],
        "repository": copy.deepcopy(inputs.scope_value["denial_repository"]),
        "observed_at": records.utc_seconds(now - timedelta(seconds=10)),
        "expires_at": records.utc_seconds(now + timedelta(seconds=60)),
        "original_sha256": "e" * 64,
    }
    value.update(changes)
    return records.GitHubDenialEvidence(canonical_json(value))


def test_fixed_sequence_retains_exact_public_originals_only(inputs, monkeypatch, caplog):
    fixed_github_fixture(monkeypatch, inputs)

    async def run():
        resolver, custody = owner(inputs)
        evidence = denial(inputs)
        try:
            await custody.stage(inputs.scope, inputs.intent, inputs.pem)
            result = await custody.verify(evidence)
            check(result.payload_bytes == inputs.payload)
            original = records.GitHubVerificationOriginal(result.verification_original_bytes)
            records.correspondence(inputs.scope, inputs.intent, custody._staged, original)
            check(original.document["denial_evidence_sha256"] == evidence.sha256)
            check(len(result.public_metadata_originals) == 8)
            check(inputs.provider.mints == 1)
            retained = (
                b"".join(result.public_metadata_originals) + result.verification_original_bytes
            )
            check(inputs.pem not in retained and inputs.provider.token.encode() not in retained)
            check(inputs.provider.service_token not in caplog.text)
            check(inputs.provider.token not in caplog.text)
            check("PRIVATE" not in repr(result))
            with pytest.raises(records.GitHubPreparationError):
                await custody.verify(evidence)
        finally:
            await custody.close()
            await resolver.close()
        check(inputs.provider.secret is None and inputs.provider.deletions == 1)
        check(not custody._active and custody._operation is None and custody._cleanup.done())
        check(resolver._client.is_closed)
        check(inputs.github_clients and all(client.is_closed for client in inputs.github_clients))

    asyncio.run(run())


@pytest.mark.parametrize(
    "fault",
    [
        "app-id",
        "app-client",
        "installation-id",
        "account-id",
        "account-type",
        "install-permission",
        "suspended",
        "token-unknown",
        "token-expired",
        "token-large",
        "token-permission",
        "repository-list-extra",
        "repository-list-total",
        "repository-list-bool",
        "continuation",
        "repository-id",
        "repository-owner",
        "repository-private",
        "denial-403",
        "denial-200",
        "commit",
        "tree-truncated",
        "tree-duplicate",
        "tree-symlink",
        "tree-submodule",
        "tree-mode",
        "tree-path",
        "tree-sha",
        "tree-large",
        "blob-sha",
        "blob-nul",
        "blob-utf8",
        "blob-large",
        "secret-echo",
        "redirect",
        "compression",
        "metadata-large",
    ],
)
def test_fixed_provider_refusals_never_retry_or_leave_custody(inputs, monkeypatch, fault, caplog):
    fixed_github_fixture(monkeypatch, inputs)

    async def run():
        resolver, custody = owner(inputs)
        try:
            await custody.stage(inputs.scope, inputs.intent, inputs.pem)
            inputs.provider.fault = fault
            with pytest.raises(records.GitHubPreparationError) as failure:
                await custody.verify(denial(inputs))
            check(str(failure.value) == "github_verification_refused")
            check(inputs.provider.mints <= 1 and inputs.provider.creations == 1)
            check(inputs.provider.secret is None and inputs.provider.deletions == 1)
            check(inputs.provider.token not in caplog.text)
            check(inputs.provider.service_token not in caplog.text)
            check(all(client.is_closed for client in inputs.github_clients))
        finally:
            await custody.close()
            await resolver.close()

    asyncio.run(run())


@pytest.mark.parametrize("field", ["namespace_ref", "secret_name", "consumer_id", "scope_sha256"])
def test_stage_correspondence_refuses_before_any_io(inputs, field):
    async def run():
        resolver, custody = owner(inputs)
        value = inputs.intent.document
        if field == "scope_sha256":
            value[field] = "f" * 64
        else:
            value["secret_ref"][field] = "different"
        try:
            with pytest.raises(records.GitHubPreparationError):
                await custody.stage(
                    inputs.scope, records.GitHubCustodyIntent(canonical_json(value)), inputs.pem
                )
            check(inputs.provider.calls == [])
        finally:
            await custody.close()
            await resolver.close()

    asyncio.run(run())


@pytest.mark.parametrize(
    "change", ["reference", "app", "installation", "repository", "expired", "future"]
)
def test_denial_correspondence_refuses_before_provider_io(inputs, monkeypatch, change):
    fixed_github_fixture(monkeypatch, inputs)

    async def run():
        resolver, custody = owner(inputs)
        value = denial(inputs).document
        if change == "reference":
            value["evidence_id"] = "other"
        elif change == "app":
            value["app_id"] += 1
        elif change == "installation":
            value["installation_id"] += 1
        elif change == "repository":
            value["repository"]["owner_id"] += 1
        elif change == "expired":
            value.update(observed_at="2000-01-01T00:00:00Z", expires_at="2000-01-01T00:00:01Z")
        else:
            value.update(observed_at="2099-01-01T00:00:00Z", expires_at="2099-01-01T00:00:01Z")
        try:
            await custody.stage(inputs.scope, inputs.intent, inputs.pem)
            with pytest.raises(records.GitHubPreparationError):
                await custody.verify(records.GitHubDenialEvidence(canonical_json(value)))
            check(not any(host == "api.github.com" for _, host, _ in inputs.provider.calls))
            check(inputs.provider.secret is None)
        finally:
            await custody.close()
            await resolver.close()

    asyncio.run(run())


@pytest.mark.parametrize(
    "boundary",
    [
        "borrow",
        "app",
        "installation",
        "mint",
        "list",
        "repo",
        "denial",
        "commit",
        "tree1",
        "tree2",
        "blob",
    ],
)
def test_cancellation_joins_each_request_and_exact_cleanup(inputs, monkeypatch, boundary):
    fixed_github_fixture(monkeypatch, inputs)

    async def run():
        resolver, custody = owner(inputs)
        provider = inputs.provider
        await custody.stage(inputs.scope, inputs.intent, inputs.pem)
        routes = {
            "borrow": "/api/v1/namespaces/"
            + inputs.config.namespace
            + "/secrets/"
            + inputs.intent.document["secret_ref"]["secret_name"],
            "app": "/app",
            "installation": "/app/installations/202",
            "mint": "/app/installations/202/access_tokens",
            "list": "/installation/repositories",
            "repo": "/repos/fixture-owner/allowed",
            "denial": "/repos/fixture-owner/denied",
            "commit": "/repos/fixture-owner/allowed/git/commits/" + "a" * 40,
            "tree1": "/repos/fixture-owner/allowed/git/trees/" + provider.root_tree,
            "tree2": "/repos/fixture-owner/allowed/git/trees/" + provider.child_tree,
            "blob": "/repos/fixture-owner/allowed/git/blobs/"
            + inputs.scope_value["object"]["blob_sha1"],
        }
        provider.block_path = routes[boundary]
        provider.entered, provider.unblock = asyncio.Event(), asyncio.Event()
        task = asyncio.create_task(custody.verify(denial(inputs)))
        try:
            await asyncio.wait_for(provider.entered.wait(), 2)
            provider.block_path = None
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, 2)
            check(provider.secret is None and provider.deletions == 1)
            check(not custody._active and custody._operation is None and custody._cleanup.done())
            check(provider.mints <= 1)
        finally:
            provider.block_path = None
            provider.unblock.set()
            await custody.close()
            await resolver.close()
        check(not [item for item in asyncio.all_tasks() if item is not asyncio.current_task()])

    asyncio.run(run())


def test_ambiguous_creation_reconciles_without_repeated_post(inputs):
    async def run():
        resolver, custody = owner(inputs)
        inputs.provider.fault = "post-unknown"
        try:
            with pytest.raises(records.GitHubPreparationError, match="github_creation_unknown"):
                await custody.stage(inputs.scope, inputs.intent, inputs.pem)
            check(
                inputs.provider.creations == 1
                and inputs.provider.deletions == 1
                and inputs.provider.secret is None
            )
            with pytest.raises(records.GitHubPreparationError):
                await custody.stage(inputs.scope, inputs.intent, inputs.pem)
        finally:
            await custody.close()
            await resolver.close()

    asyncio.run(run())


@pytest.mark.parametrize("fault", ["borrow-uid", "borrow-key", "borrow-generation", "borrow-spki"])
def test_secret_substitution_refuses_material(inputs, fault):
    async def run():
        resolver, custody = owner(inputs)
        try:
            await custody.stage(inputs.scope, inputs.intent, inputs.pem)
            inputs.provider.fault = fault
            with pytest.raises(records.GitHubPreparationError):
                async with custody.borrow():
                    raise AssertionError("substituted_material_borrowed")
            check(inputs.provider.secret is None)
        finally:
            await custody.close()
            await resolver.close()

    asyncio.run(run())


def test_ambiguous_foreign_creation_never_acquires_deletion_authority(inputs):
    async def run():
        resolver, custody = owner(inputs)
        inputs.provider.fault = "post-foreign"
        try:
            with pytest.raises(records.GitHubPreparationError, match="github_cleanup_unknown"):
                await custody.stage(inputs.scope, inputs.intent, inputs.pem)
            check(inputs.provider.secret is not None and inputs.provider.deletions == 0)
            check(inputs.provider.creations == 1)
            with pytest.raises(records.GitHubPreparationError, match="github_cleanup_unknown"):
                await custody.close()
            check(inputs.provider.deletions == 0 and custody._cleanup.done())
        finally:
            await resolver.close()
            # This is explicit fixture-owned teardown of a simulated foreign
            # object, not product cleanup success or custody qualification.
            inputs.provider.secret = None

    asyncio.run(run())


@pytest.mark.parametrize("operation", ["stage", "borrow", "verify"])
@pytest.mark.parametrize("failure", ["rejected-delete", "timeout", "failed-absence"])
@pytest.mark.parametrize("repeated", [False, True])
def test_cancellation_preserved_when_cleanup_fails(
    inputs, monkeypatch, operation, failure, repeated
):
    fixed_github_fixture(monkeypatch, inputs)

    async def run():
        resolver, custody = owner(inputs)
        provider = inputs.provider
        entered, deletion, release_delete = asyncio.Event(), asyncio.Event(), asyncio.Event()
        attempts, original_secret, armed = [], None, False

        async def controlled(request):
            nonlocal original_secret
            provider.calls.append((request.method, request.url.host, request.url.path))
            if request.method == "DELETE":
                attempts.append(json.loads(request.content))
                deletion.set()
                await release_delete.wait()
                if failure == "rejected-delete":
                    return httpx.Response(403, json={"kind": "Status"})
                if failure == "timeout":
                    await asyncio.Event().wait()  # Actual fixed request timeout.
                original_secret = copy.deepcopy(provider.secret)
                return provider.kube(request)
            if failure == "failed-absence" and attempts and request.method == "GET":
                return httpx.Response(200, json=original_secret)
            if armed and (
                (operation == "stage" and request.method == "POST")
                or (operation == "borrow" and request.method == "GET")
            ):
                if operation == "stage":
                    provider.kube(request)  # Creation happened; response remains unknown.
                entered.set()
                await asyncio.Event().wait()
            return provider.kube(request)

        # Replace only the controlled fixture handler; the original concrete
        # resolver client, owner and product requests remain in use.
        resolver._client._transport.handler = controlled
        task = None
        try:
            if operation != "stage":
                await custody.stage(inputs.scope, inputs.intent, inputs.pem)
            armed = True
            if operation == "verify":
                provider.block_path = "/app"
                provider.entered, provider.unblock = entered, asyncio.Event()
                task = asyncio.create_task(custody.verify(denial(inputs)))
            elif operation == "stage":
                task = asyncio.create_task(custody.stage(inputs.scope, inputs.intent, inputs.pem))
            else:

                async def borrow():
                    async with custody.borrow():
                        raise AssertionError("unexpected_borrow")

                task = asyncio.create_task(borrow())
            await asyncio.wait_for(entered.wait(), 2)
            armed = False
            task.cancel("original-cancellation")
            await asyncio.wait_for(deletion.wait(), 2)
            if repeated:
                task.cancel()
                await asyncio.sleep(0)
                task.cancel()
                await asyncio.sleep(0)
                check(not task.done())
            release_delete.set()
            with pytest.raises(asyncio.CancelledError) as cancelled:
                await asyncio.wait_for(task, 5)
            check(cancelled.value.args == ("original-cancellation",))
            check(task.cancelled() and custody._cleanup.done())
            check(custody._cleanup.exception() is not None)
            with pytest.raises(records.GitHubPreparationError, match="github_cleanup_unknown"):
                await custody.close()
            check(len(attempts) == 1 and attempts[0]["preconditions"] == {"uid": provider.uid})
            check((provider.secret is None) == (failure == "failed-absence"))
            check(not custody._active and custody._operation is None)
        finally:
            release_delete.set()
            if task is not None:
                with suppress(BaseException):
                    await task
            with suppress(records.GitHubPreparationError):
                await custody.close()
            await resolver.close()
            # Failed cleanup deliberately remains uncertain. This is independent
            # fixture teardown, never evidence of product cleanup success.
            provider.secret = None
        check(not [item for item in asyncio.all_tasks() if item is not asyncio.current_task()])

    asyncio.run(run())


@pytest.mark.parametrize("helper", ["custody", "transport"])
def test_join_cancellation_precedes_later_failure_and_retains_outcome(helper):
    from ai_support.credential_connections.github_custody import _join
    from ai_support.credential_connections.github_transport import _finish

    async def run():
        started, finish = asyncio.Event(), asyncio.Event()

        async def failing():
            started.set()
            await finish.wait()
            raise records.GitHubPreparationError("controlled_cleanup_failure")

        task = asyncio.create_task(failing())
        join = _join if helper == "custody" else _finish
        waiter = asyncio.create_task(join(task))
        await started.wait()
        waiter.cancel("first-cancellation")
        await asyncio.sleep(0)
        waiter.cancel()
        await asyncio.sleep(0)
        check(not waiter.done())
        finish.set()
        try:
            with pytest.raises(asyncio.CancelledError) as cancelled:
                await waiter
            check(cancelled.value.args == ("first-cancellation",))
            check(task.done() and not task.cancelled())
            check(type(task.exception()) is records.GitHubPreparationError)
            with pytest.raises(records.GitHubPreparationError, match="controlled_cleanup_failure"):
                await join(task)
        finally:
            with suppress(BaseException):
                await task

    asyncio.run(run())
