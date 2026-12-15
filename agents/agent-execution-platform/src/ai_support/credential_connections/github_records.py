"""Closed GitHub preparation observations; parsing grants no access or custody."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime

from ai_support.contracts import canonical_json, strict_json

MAX_RECORD = 65_536
MAX_METADATA = 1_048_576
MAX_RETAINED = 8 * MAX_METADATA
MAX_PAYLOAD = 1_048_576
SAFE_INTEGER = 9_007_199_254_740_991
API_ORIGIN = "https://api.github.com"
API_VERSION = "2026-03-10"
PERMISSIONS = {"contents": "read", "metadata": "read"}


class GitHubPreparationError(ValueError):
    """Fixed, nonsecret refusal; no provider response or credential diagnostics."""


def require(condition):
    if not condition:
        raise GitHubPreparationError("github_preparation_refused")


def text(value, maximum=512):
    require(type(value) is str and 1 <= len(value) <= maximum and "\x00" not in value)
    value.encode("utf-8", errors="strict")
    return value


def integer(value, minimum=1, maximum=SAFE_INTEGER):
    require(type(value) is int and minimum <= value <= maximum)
    return value


def digest(value, size=64):
    require(type(value) is str and re.fullmatch("[0-9a-f]{" + str(size) + "}", value) is not None)
    return value


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def timestamp(value):
    require(
        type(value) is str
        and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value)
        is not None
    )
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def utc_seconds(value):
    require(type(value) is datetime and value.tzinfo is not None and value.utcoffset() is not None)
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def closed(value, fields):
    require(type(value) is dict and set(value) == set(fields.split()))


def path_segments(value):
    text(value, 1024)
    require(len(value.encode("utf-8")) <= 1024)
    parts = value.split("/")
    require(1 <= len(parts) <= 16 and parts[-1].endswith(".md"))
    for part in parts:
        segment(part)
    return parts


def segment(value):
    text(value, 255)
    require(value not in {".", ".."} and len(value.encode("utf-8")) <= 255)
    require(not any(ord(char) < 32 or ord(char) == 127 or char in "\\/" for char in value))
    return value


def repository(value, private):
    closed(value, "id owner_id owner_login name private")
    integer(value["id"])
    integer(value["owner_id"])
    for field, limit in (("owner_login", 100), ("name", 100)):
        name = value[field]
        require(
            type(name) is str
            and re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", name) is not None
            and name not in {".", ".."}
            and len(name) <= limit
        )
    require(type(value["private"]) is bool and value["private"] is private)


def permissions(value):
    require(type(value) is dict and value == PERMISSIONS)


def client_id(value):
    text(value, 128)
    require(value.isascii() and all(32 <= ord(char) < 127 for char in value))


def _document(raw):
    require(type(raw) is bytes and 1 <= len(raw) <= MAX_RECORD)
    value = strict_json(raw, max_bytes=MAX_RECORD)
    pending = [value]
    while pending:
        item = pending.pop()
        require(type(item) is not float)
        if type(item) is dict:
            pending.extend(item.values())
        elif type(item) is list:
            pending.extend(item)
    require(canonical_json(value) == raw)
    return value


@dataclass(frozen=True, slots=True, repr=False)
class _Record:
    raw: bytes

    def __post_init__(self):
        try:
            value = _document(self.raw)
            self._validate(value)
        except (TypeError, ValueError, UnicodeError, OverflowError, RecursionError, KeyError):
            raise GitHubPreparationError("github_record_refused") from None

    @property
    def document(self):
        return _document(self.raw)

    @property
    def sha256(self):
        return sha(self.raw)

    def __repr__(self):
        return "<" + type(self).__name__ + " inert>"


class GitHubScope(_Record):
    __slots__ = ()

    def _validate(self, value):
        identifiers = "tenant_id application_project_id environment_id source_profile_id corpus_id connection_id integration_profile_id integration_identity_id authentication_profile_id destination_binding_id provider_definition_id resource_id acquisition_identity_binding_id entitlement_resolver_id denial_evidence_ref"
        closed(
            value,
            "schema_version kind api_origin api_version app_id app_client_id installation_id account_id account_type repository object permissions denial_repository "
            + identifiers,
        )
        require(type(value["schema_version"]) is int and value["schema_version"] == 1)
        require(
            value["kind"] == "github-markdown-scope"
            and value["api_origin"] == API_ORIGIN
            and value["api_version"] == API_VERSION
        )
        for field in identifiers.split():
            text(value[field])
        for field in ("app_id", "installation_id", "account_id"):
            integer(value[field])
        client_id(value["app_client_id"])
        require(value["account_type"] in {"User", "Organization"})
        repository(value["repository"], False)
        repository(value["denial_repository"], True)
        require(value["repository"]["id"] != value["denial_repository"]["id"])
        require(
            (value["repository"]["owner_login"], value["repository"]["name"])
            != (value["denial_repository"]["owner_login"], value["denial_repository"]["name"])
        )
        permissions(value["permissions"])
        obj = value["object"]
        closed(obj, "commit_sha1 path blob_sha1 payload_sha256 maximum_bytes")
        digest(obj["commit_sha1"], 40)
        digest(obj["blob_sha1"], 40)
        digest(obj["payload_sha256"])
        integer(obj["maximum_bytes"], maximum=MAX_PAYLOAD)
        path_segments(obj["path"])


class GitHubCustodyIntent(_Record):
    __slots__ = ()

    def _validate(self, value):
        ids = "tenant_id application_project_id environment_id deployment_id operation_id connection_id identity_id native_profile_id review_evidence_id recovery_generation"
        generations = "connection_generation authorization_generation credential_generation identity_generation native_profile_revision desired_generation configuration_head_revision"
        digests = "scope_sha256 identity_intent_digest native_configuration_digest reviewed_configuration_digest configuration_digest import_receipt_sha256 release_manifest_digest registry_sha256 custody_binding_sha256"
        closed(value, "schema_version kind secret_ref " + ids + " " + generations + " " + digests)
        require(
            type(value["schema_version"]) is int
            and value["schema_version"] == 1
            and value["kind"] == "github-app-custody-intent"
        )
        for field in ids.split():
            text(value[field])
        for field in generations.split():
            integer(value[field])
        for field in digests.split():
            digest(value[field])
        ref = value["secret_ref"]
        closed(ref, "namespace_ref secret_name key consumer_id")
        for field in ref:
            text(ref[field])


class GitHubStagedCredential(_Record):
    __slots__ = ()

    def _validate(self, value):
        closed(
            value,
            "schema_version kind custody_intent_sha256 custody_binding_sha256 namespace name uid credential_generation key public_key_spki_sha256",
        )
        require(
            type(value["schema_version"]) is int
            and value["schema_version"] == 1
            and value["kind"] == "github-app-staged-credential"
            and value["key"] == "private_key"
        )
        for field in ("custody_intent_sha256", "custody_binding_sha256", "public_key_spki_sha256"):
            digest(value[field])
        for field in ("namespace", "name", "uid"):
            text(value[field])
        integer(value["credential_generation"])


class GitHubDenialEvidence(_Record):
    __slots__ = ()

    def _validate(self, value):
        closed(
            value,
            "schema_version kind evidence_id issuer_id app_id installation_id repository observed_at expires_at original_sha256",
        )
        require(type(value["schema_version"]) is int and value["schema_version"] == 1)
        require(value["kind"] == "github-private-repository-denial-evidence")
        text(value["evidence_id"])
        text(value["issuer_id"])
        integer(value["app_id"])
        integer(value["installation_id"])
        repository(value["repository"], True)
        digest(value["original_sha256"])
        require(timestamp(value["observed_at"]) < timestamp(value["expires_at"]))


def denial_correspondence(scope, evidence):
    """Actual-time correspondence only; issuer/original authentication is external."""
    require(type(scope) is GitHubScope and type(evidence) is GitHubDenialEvidence)
    s, e = scope.document, evidence.document
    require(e["evidence_id"] == s["denial_evidence_ref"])
    require(e["app_id"] == s["app_id"] and e["installation_id"] == s["installation_id"])
    require(e["repository"] == s["denial_repository"])
    require(timestamp(e["observed_at"]) <= datetime.now(UTC) < timestamp(e["expires_at"]))


class GitHubVerificationOriginal(_Record):
    __slots__ = ()

    def _validate(self, value):
        digests = "scope_sha256 custody_intent_sha256 staged_credential_sha256 denial_evidence_sha256 app_response_sha256 installation_response_sha256 repository_list_response_sha256 repository_response_sha256 commit_response_sha256 payload_sha256"
        ids = "observed_app_id observed_installation_id observed_account_id observed_repository_id observed_repository_owner_id denial_repository_id"
        closed(
            value,
            "schema_version kind started_at completed_at token_expires_at observed_app_client_id observed_account_type observed_repository_private observed_repository_ids observed_permissions denial_http_status tree_response_sha256s commit_sha1 path blob_sha1 payload_bytes "
            + digests
            + " "
            + ids,
        )
        require(
            type(value["schema_version"]) is int
            and value["schema_version"] == 1
            and value["kind"] == "github-app-verification-observation"
        )
        for field in digests.split():
            digest(value[field])
        for field in ids.split():
            integer(value[field])
        client_id(value["observed_app_client_id"])
        require(value["observed_account_type"] in {"User", "Organization"})
        require(value["observed_repository_private"] is False)
        require(
            type(value["observed_repository_ids"]) is list
            and len(value["observed_repository_ids"]) == 1
        )
        integer(value["observed_repository_ids"][0])
        require(value["observed_repository_ids"] == [value["observed_repository_id"]])
        permissions(value["observed_permissions"])
        require(type(value["denial_http_status"]) is int and value["denial_http_status"] == 404)
        require(
            timestamp(value["started_at"])
            <= timestamp(value["completed_at"])
            < timestamp(value["token_expires_at"])
        )
        path_segments(value["path"])
        digest(value["commit_sha1"], 40)
        digest(value["blob_sha1"], 40)
        integer(value["payload_bytes"], maximum=MAX_PAYLOAD)
        trees = value["tree_response_sha256s"]
        require(type(trees) is list and len(trees) == len(path_segments(value["path"])))
        for item in trees:
            digest(item)


def correspondence(scope, intent, staged=None, observation=None):
    """Compare only exact declared records, never authenticate their producer."""
    require(type(scope) is GitHubScope and type(intent) is GitHubCustodyIntent)
    s, i = scope.document, intent.document
    require(i["scope_sha256"] == scope.sha256)
    for field in ("tenant_id", "application_project_id", "environment_id", "connection_id"):
        require(s[field] == i[field])
    require(i["identity_id"] == s["integration_identity_id"])
    require(
        i["secret_ref"]["key"] == "private_key"
        and i["secret_ref"]["consumer_id"] == s["acquisition_identity_binding_id"]
    )
    require(i["secret_ref"]["secret_name"] == "aep-github-credential-" + i["operation_id"])
    if staged is None:
        require(observation is None)
        return
    require(type(staged) is GitHubStagedCredential)
    c = staged.document
    require(
        c["custody_intent_sha256"] == intent.sha256
        and c["custody_binding_sha256"] == i["custody_binding_sha256"]
    )
    require(
        c["credential_generation"] == i["credential_generation"]
        and c["namespace"] == i["secret_ref"]["namespace_ref"]
        and c["name"] == i["secret_ref"]["secret_name"]
    )
    if observation is None:
        return
    require(type(observation) is GitHubVerificationOriginal)
    o = observation.document
    require(
        o["scope_sha256"] == scope.sha256
        and o["custody_intent_sha256"] == intent.sha256
        and o["staged_credential_sha256"] == staged.sha256
    )
    for target, expected in {
        "observed_app_id": s["app_id"],
        "observed_app_client_id": s["app_client_id"],
        "observed_installation_id": s["installation_id"],
        "observed_account_id": s["account_id"],
        "observed_account_type": s["account_type"],
        "observed_repository_id": s["repository"]["id"],
        "observed_repository_owner_id": s["repository"]["owner_id"],
        "denial_repository_id": s["denial_repository"]["id"],
        "commit_sha1": s["object"]["commit_sha1"],
        "path": s["object"]["path"],
        "blob_sha1": s["object"]["blob_sha1"],
        "payload_sha256": s["object"]["payload_sha256"],
    }.items():
        require(o[target] == expected)
    require(o["payload_bytes"] <= s["object"]["maximum_bytes"])


@dataclass(frozen=True, slots=True, repr=False)
class GitHubReadResult:
    verification_original_bytes: bytes
    public_metadata_originals: tuple[bytes, ...]
    payload_bytes: bytes

    def __post_init__(self):
        original = GitHubVerificationOriginal(self.verification_original_bytes).document
        require(
            type(self.public_metadata_originals) is tuple
            and 1 <= len(self.public_metadata_originals) <= 24
        )
        require(
            all(
                type(raw) is bytes and 0 < len(raw) <= MAX_METADATA
                for raw in self.public_metadata_originals
            )
        )
        require(sum(len(raw) for raw in self.public_metadata_originals) <= MAX_RETAINED)
        expected = [
            original[name]
            for name in (
                "app_response_sha256",
                "installation_response_sha256",
                "repository_list_response_sha256",
                "repository_response_sha256",
            )
        ]
        expected += [None, original["commit_response_sha256"], *original["tree_response_sha256s"]]
        require(len(expected) == len(self.public_metadata_originals))
        require(
            all(
                expected_hash is None or sha(raw) == expected_hash
                for raw, expected_hash in zip(self.public_metadata_originals, expected, strict=True)
            )
        )
        require(
            type(self.payload_bytes) is bytes
            and 1 <= len(self.payload_bytes) <= MAX_PAYLOAD
            and b"\x00" not in self.payload_bytes
        )
        try:
            self.payload_bytes.decode("utf-8", errors="strict")
        except UnicodeError:
            raise GitHubPreparationError("github_payload_refused") from None
        require(
            sha(self.payload_bytes) == original["payload_sha256"]
            and len(self.payload_bytes) == original["payload_bytes"]
        )
        require(
            hashlib.sha1(
                b"blob "
                + str(len(self.payload_bytes)).encode("ascii")
                + b"\x00"
                + self.payload_bytes
            ).hexdigest()
            == original["blob_sha1"]
        )

    def __repr__(self):
        return "<GitHubReadResult inert>"
