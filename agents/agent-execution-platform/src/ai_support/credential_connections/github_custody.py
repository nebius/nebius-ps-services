"""Private creation lifetime over the actual deployment-bound Secret resolver.

An inert staged record is never a deletion capability. This component does not
authenticate configuration, enroll an identity, activate a connection or grant
content access. Releasing references is not secret-memory zeroization.
"""

from __future__ import annotations

import asyncio
import base64
import secrets
import time
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from urllib.parse import quote

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from ai_support.contracts import canonical_json, strict_json
from ai_support.login_credentials import (
    _DNS_LABEL,
    KubernetesCredentialResolver,
    _service_account_token,
)

from .github_records import (
    GitHubPreparationError,
    GitHubStagedCredential,
    correspondence,
    require,
    sha,
)

_SECRET_BYTES = 196_608
_KEY_BYTES = 65_536
_REQUEST_SECONDS = 3.0
_ANNOTATION = "agent-execution-platform.io/github-"


async def _join(task):
    """Join the one original task even if its waiting caller is cancelled again."""
    cancelled = None
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError as error:
            if cancelled is None:
                cancelled = error
        except BaseException:
            # Defer the joined task's failure until cancellation precedence is
            # resolved. Its original exception remains retrievable on the task.
            if not task.done():
                raise
    if cancelled is not None:
        # Observe a cleanup failure, but cancellation remains the caller's result.
        if not task.cancelled():
            task.exception()
        raise cancelled
    return task.result()


class _Deadline:
    __slots__ = ("end", "monotonic_end")

    def __init__(self, native_deadline, credential_valid_until):
        now = datetime.now(UTC)
        for value in (native_deadline, credential_valid_until):
            require(
                type(value) is datetime
                and value.tzinfo is not None
                and value.utcoffset() is not None
            )
        self.end = min(native_deadline, credential_valid_until)
        remaining = min(30.0, (self.end - now).total_seconds())
        require(remaining > 0)
        self.monotonic_end = time.monotonic() + remaining

    def remaining(self):
        remaining = min(
            self.monotonic_end - time.monotonic(), (self.end - datetime.now(UTC)).total_seconds()
        )
        require(remaining > 0)
        return remaining


def _key(raw):
    try:
        require(type(raw) is bytes and 0 < len(raw) <= _KEY_BYTES)
        # load_pem_private_key alone accepts trailing input. Admit exactly one
        # unencrypted PKCS8 or RSA PEM block, with only surrounding whitespace.
        stripped = raw.strip()
        pairs = (
            (b"-----BEGIN PRIVATE KEY-----", b"-----END PRIVATE KEY-----"),
            (b"-----BEGIN RSA PRIVATE KEY-----", b"-----END RSA PRIVATE KEY-----"),
        )
        require(
            any(
                stripped.startswith((start + b"\n", start + b"\r\n"))
                and stripped.endswith(end)
                and stripped.count(b"-----BEGIN ") == 1
                and stripped.count(b"-----END ") == 1
                for start, end in pairs
            )
        )
        value = serialization.load_pem_private_key(raw, password=None)
        require(isinstance(value, rsa.RSAPrivateKey) and 2048 <= value.key_size <= 8192)
        public = value.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        return value, sha(public)
    except (TypeError, ValueError, OverflowError):
        raise GitHubPreparationError("github_key_refused") from None


class _BorrowedKey:
    __slots__ = ("_value", "_pem")

    def __init__(self, raw):
        self._value, _ = _key(raw)
        self._pem = raw

    def _release(self):
        self._value = self._pem = None

    def __repr__(self):
        return "<GitHubBorrowedKey redacted>"

    def __reduce_ex__(self, protocol):
        raise TypeError("GitHub credential material cannot be serialized")


class _GitHubCustody:
    """One in-process creation attempt and its UID-bound cleanup lifetime."""

    __slots__ = (
        "_resolver",
        "_config",
        "_client",
        "scope",
        "intent",
        "_deadline",
        "_binding",
        "_nonce",
        "_spki",
        "_key_sha",
        "_staged",
        "_attempted",
        "_ambiguous",
        "_closed",
        "_cleanup",
        "_active",
        "_borrowed",
        "_loop",
        "_operation",
        "_verification_attempted",
    )

    def __init__(self, resolver, *, native_deadline, credential_valid_until):
        require(type(resolver) is KubernetesCredentialResolver and not resolver._closed)
        self._resolver, self._config, self._client = resolver, resolver._config, resolver._client
        self.scope = self.intent = None
        self._deadline = _Deadline(native_deadline, credential_valid_until)
        self._binding = {}
        self._nonce = secrets.token_hex(32)
        self._spki = self._key_sha = self._staged = None
        self._attempted = self._ambiguous = self._closed = False
        self._verification_attempted = False
        self._operation = None
        self._cleanup = None
        self._active = set()
        self._borrowed = set()
        self._loop = asyncio.get_running_loop()

    def __repr__(self):
        return "<GitHubCustody redacted>"

    def __reduce_ex__(self, protocol):
        raise TypeError("GitHub custody cannot be serialized")

    def _bound(self, *, cleanup=False):
        require(asyncio.get_running_loop() is self._loop)
        require(
            not self._resolver._closed
            and self._resolver._config is self._config
            and self._resolver._client is self._client
        )
        if not cleanup:
            require(not self._closed)
            self._deadline.remaining()
        if self.scope is not None:
            correspondence(self.scope, self.intent, self._staged)

    def _url(self, *, collection=False):
        value = self.intent.document
        suffix = "/api/v1/namespaces/" + quote(self._config.namespace, safe="") + "/secrets"
        if not collection:
            suffix += "/" + quote(value["secret_ref"]["secret_name"], safe="")
        return self._config.api_origin + suffix

    async def _request(self, method, *, body=None, cleanup=False):
        self._bound(cleanup=cleanup)
        bound = _REQUEST_SECONDS if cleanup else min(_REQUEST_SECONDS, self._deadline.remaining())
        token = _service_account_token(self._config.token_file)
        try:
            async with asyncio.timeout(bound):
                async with self._client.stream(
                    method,
                    self._url(collection=method == "POST"),
                    content=body,
                    headers={
                        "Authorization": "Bearer " + token,
                        "Accept": "application/json",
                        "Content-Type": "application/json",
                        "Accept-Encoding": "identity",
                    },
                ) as response:
                    require(response.headers.get("content-encoding", "identity") == "identity")
                    content = bytearray()
                    async for part in response.aiter_bytes():
                        require(len(content) + len(part) <= _SECRET_BYTES)
                        content.extend(part)
                    self._bound(cleanup=cleanup)
                    return response.status_code, bytes(content)
        except (httpx.HTTPError, TimeoutError, ValueError, OSError):
            raise GitHubPreparationError("github_custody_unavailable") from None
        finally:
            token = None

    def _secret(self, raw, *, require_uid=None):
        try:
            value = strict_json(raw, max_bytes=_SECRET_BYTES)
            require(
                type(value) is dict
                and value.get("apiVersion") == "v1"
                and value.get("kind") == "Secret"
                and value.get("type") == "Opaque"
                and value.get("immutable") is True
                and "stringData" not in value
            )
            metadata, data = value.get("metadata"), value.get("data")
            require(type(metadata) is dict and type(data) is dict and set(data) == {"private_key"})
            ref = self.intent.document["secret_ref"]
            require(
                metadata.get("namespace") == self._config.namespace
                and metadata.get("name") == ref["secret_name"]
                and metadata.get("annotations") == self._binding
            )
            uid = metadata.get("uid")
            require(type(uid) is str and 1 <= len(uid) <= 512 and "\x00" not in uid)
            require(require_uid is None or uid == require_uid)
            require(not metadata.get("deletionTimestamp") and not metadata.get("finalizers"))
            require(type(data["private_key"]) is str)
            key_bytes = base64.b64decode(data["private_key"], validate=True)
            _, spki = _key(key_bytes)
            require(spki == self._spki and sha(key_bytes) == self._key_sha)
            return uid, key_bytes
        except (TypeError, ValueError, KeyError, UnicodeError, RecursionError):
            raise GitHubPreparationError("github_custody_substitution") from None

    def _retain(self, uid):
        value = self.intent.document
        self._staged = GitHubStagedCredential(
            canonical_json(
                {
                    "schema_version": 1,
                    "kind": "github-app-staged-credential",
                    "custody_intent_sha256": self.intent.sha256,
                    "custody_binding_sha256": value["custody_binding_sha256"],
                    "namespace": self._config.namespace,
                    "name": value["secret_ref"]["secret_name"],
                    "uid": uid,
                    "credential_generation": value["credential_generation"],
                    "key": "private_key",
                    "public_key_spki_sha256": self._spki,
                }
            )
        )
        correspondence(self.scope, self.intent, self._staged)

    async def stage(self, scope, intent, protected_material):
        self._bound()
        require(not self._attempted)
        correspondence(scope, intent)
        value = intent.document
        name = value["secret_ref"]["secret_name"]
        require(value["secret_ref"]["namespace_ref"] == self._config.namespace)
        require(len(name) <= 253 and all(_DNS_LABEL.fullmatch(part) for part in name.split(".")))
        private_key = protected_material
        _, self._spki = _key(private_key)
        self._key_sha = sha(private_key)
        self.scope, self.intent = scope, intent
        self._binding = {
            _ANNOTATION + "intent": intent.sha256,
            _ANNOTATION + "binding": value["custody_binding_sha256"],
            _ANNOTATION + "generation": str(value["credential_generation"]),
            _ANNOTATION + "consumer": value["secret_ref"]["consumer_id"],
            _ANNOTATION + "creation": self._nonce,
            _ANNOTATION + "spki": self._spki,
        }
        ref = self.intent.document["secret_ref"]
        body = canonical_json(
            {
                "apiVersion": "v1",
                "kind": "Secret",
                "metadata": {
                    "namespace": self._config.namespace,
                    "name": ref["secret_name"],
                    "annotations": self._binding,
                },
                "immutable": True,
                "type": "Opaque",
                "data": {"private_key": base64.b64encode(private_key).decode("ascii")},
            }
        )
        self._attempted = self._ambiguous = True
        task = asyncio.create_task(self._request("POST", body=body))
        self._active.add(task)
        try:
            status, raw = await asyncio.shield(task)
            require(status == 201)
            uid, _ = self._secret(raw)
            self._retain(uid)
            self._ambiguous = False
            self._bound()
            return self._staged
        except BaseException as error:
            if not task.done():
                task.cancel()
            with suppress(BaseException):
                await _join(task)
            # Cleanup owns one exact-name reconciliation after an ambiguous
            # POST. It never repeats creation or trusts a parsed staged record.
            if isinstance(error, asyncio.CancelledError):
                # The retained cleanup task still records any failure; a later
                # close reports it without retrying or claiming cleanup success.
                with suppress(BaseException):
                    await self.close()
                raise
            await self.close()
            raise GitHubPreparationError("github_creation_unknown") from None
        finally:
            self._active.discard(task)
            private_key = protected_material = body = None

    @asynccontextmanager
    async def borrow(self):
        self._bound()
        require(self._staged is not None and not self._ambiguous)
        task = asyncio.create_task(self._request("GET"))
        self._active.add(task)
        material = None
        try:
            status, raw = await asyncio.shield(task)
            require(status == 200)
            _, raw_key = self._secret(raw, require_uid=self._staged.document["uid"])
            material = _BorrowedKey(raw_key)
            self._borrowed.add(material)
            self._bound()
            yield material
            self._bound()
        except BaseException as error:
            if not task.done():
                task.cancel()
            with suppress(BaseException):
                await _join(task)
            # The owner-created verification task is joined by verify/close;
            # it must not recursively wait for the cleanup that is joining it.
            if asyncio.current_task() is not self._operation:
                if isinstance(error, asyncio.CancelledError):
                    with suppress(BaseException):
                        await self.close()
                else:
                    await self.close()
            raise
        finally:
            self._active.discard(task)
            if material is not None:
                material._release()
                self._borrowed.discard(material)

    async def verify(self, denial_evidence):
        from .github_transport import _verify

        self._bound()
        require(self._staged is not None and not self._verification_attempted)
        self._verification_attempted = True
        task = asyncio.create_task(_verify(self, denial_evidence))
        self._operation = task
        try:
            result = await asyncio.shield(task)
            self._bound()
            return result
        except BaseException as error:
            if not task.done():
                task.cancel()
            with suppress(BaseException):
                await _join(task)
            if isinstance(error, asyncio.CancelledError):
                with suppress(BaseException):
                    await self.close()
            else:
                await self.close()
            raise
        finally:
            self._operation = None

    async def _close(self):
        if self._operation is not None:
            if not self._operation.done():
                self._operation.cancel()
            with suppress(BaseException):
                await _join(self._operation)
        for task in tuple(self._active):
            if not task.done():
                task.cancel()
        for task in tuple(self._active):
            with suppress(BaseException):
                await _join(task)
        for material in tuple(self._borrowed):
            material._release()
        self._borrowed.clear()
        if not self._attempted:
            return
        if self._ambiguous:
            status, raw = await self._request("GET", cleanup=True)
            if status == 404:
                return
            require(status == 200)
            uid, _ = self._secret(raw)
            self._retain(uid)
            self._ambiguous = False
        require(self._staged is not None)
        uid = self._staged.document["uid"]
        body = canonical_json(
            {"apiVersion": "v1", "kind": "DeleteOptions", "preconditions": {"uid": uid}}
        )
        status, _ = await self._request("DELETE", body=body, cleanup=True)
        require(status in {200, 202, 404})
        status, _ = await self._request("GET", cleanup=True)
        require(status == 404)

    async def close(self):
        require(asyncio.get_running_loop() is self._loop)
        self._closed = True
        if self._cleanup is None:
            self._cleanup = asyncio.create_task(self._close())
        try:
            await _join(self._cleanup)
        except asyncio.CancelledError:
            raise
        except Exception:
            raise GitHubPreparationError("github_cleanup_unknown") from None
